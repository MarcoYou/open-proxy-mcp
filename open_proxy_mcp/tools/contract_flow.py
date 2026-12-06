"""Present dated, source-backed relationships supplied by a fresh filing analysis."""
from datetime import date
from typing import Annotated, Literal

from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator


Party = Annotated[str, Field(min_length=1, max_length=80)]
Status = Literal["cash", "investment_executed", "noncash", "investment_commitment", "purchase_commitment", "intent", "guarantee", "recognized_revenue", "receivable", "financing_available", "customer", "debt_issued"]


class ContractEdge(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    payer: Party = Field(description="돈·주식·보증을 제공하는 당사자. 서비스 구매자 → 공급자.")
    recipient: Party
    status: Status = Field(description="cash는 송금·납입 근거가 있는 경우만. 주식 교부는 noncash. 매출만 인식했고 수금은 확인되지 않으면 recognized_revenue.")
    amount: str | None = Field(default=None, max_length=110, description="원문 통화와 상한·합계 범위를 포함. 개별 금액이 공개되지 않았으면 생략.")
    period: str = Field(default="", max_length=110, description="원문에 표시된 매출 집계기간 또는 잔액·누적 집행 기준일")
    terms: str = Field(min_length=1, max_length=700, description="계약 기간·조건과 실제 지급 확인 범위.")
    source_date: date = Field(description="근거 원문 공개일")
    source_url: HttpUrl = Field(description="이번 분석에서 확인한 SEC 원문 또는 발행사 공식 발표의 HTTPS 링크")

    supporting_source_url: HttpUrl | None = Field(default=None, description="배정표와 거래 종결 등 다른 원문이 필요한 경우의 보충 근거")

    @field_validator("source_url", "supporting_source_url")
    @classmethod
    def public_link(cls, value):
        if value is not None and (value.scheme != "https" or value.username or value.password):
            raise ValueError("근거 원문은 인증 정보 없는 HTTPS 주소여야 합니다.")
        return value

    @model_validator(mode="after")
    def check_parties(self):
        if self.payer.casefold() == self.recipient.casefold():
            raise ValueError("지급자와 수취인을 구분하세요.")
        return self


class ContractFlowQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["contract_flow"]
    as_of: date = Field(description="이번 분석의 공개 자료 기준일")
    focus: Party | None = Field(default=None, description="질문에서 중심으로 보고 싶은 회사. edges에 있는 당사자 이름을 사용한다.")
    edges: list[ContractEdge] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def check_sources(self):
        if any(edge.source_date > self.as_of for edge in self.edges):
            raise ValueError("조회 기준일 이후에 공개된 근거가 있습니다.")
        return self

    def result(self, *, scope="", include_edges=False):
        view = self.model_dump(mode="json")
        lines = [f"{self.as_of} 기준, 근거 원문이 있는 자금·계약 관계 {len(self.edges)}건. 선을 선택하면 조건과 출처가 열립니다."]
        if scope:
            view["scope"] = scope
            lines.append(scope)
        if include_edges:
            lines.extend(f"{e.payer} → {e.recipient} · {e.status} · {e.amount or '원문 참조'} · {e.period} {e.terms} [{e.source_date}]({e.source_url})" for e in self.edges)
        return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))],
                              structured_content={"contract_flow": view}, meta={"opm/contract-flow": view})
