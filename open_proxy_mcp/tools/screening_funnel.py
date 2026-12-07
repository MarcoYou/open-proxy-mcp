"""Display the successive populations measured by a Korean equity screen."""
import asyncio
from datetime import date
from typing import Annotated, Literal

from mcp.types import CallToolResult, TextContent
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from open_proxy_mcp.services.company import company_ambiguous_warning, company_not_found_warning, resolve_company_query
from open_proxy_mcp.services.dart_safety import DART_EXTERNAL_ERRORS
from open_proxy_mcp.services.screener import closing_market_caps

Label = Annotated[str, Field(min_length=1, max_length=100)]
Count = Annotated[int, Field(strict=True, ge=0)]


class FunnelInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ScreenStage(FunnelInput):
    label: Label
    remaining: Count = Field(validation_alias=AliasChoices("remaining", "count"), description="이 단계까지 모든 조건을 통과한 기업 수. 첫 행은 모집단.")
    held: Count | None = Field(default=None, description="이번 단계에서 자료 부족으로 보류된 수. 확인된 0과 미집계를 구분.")
    detail: str = Field(default="", max_length=1500, description="적용한 조건과 근거. 자료 부족·탈락 사유와 확인된 회사명도 기재.")


class ScreenCandidate(FunnelInput):
    ticker: str | None = Field(default=None, pattern=r"^[0-9A-Z]{6}$")
    name: Label
    metrics: dict[Label, Label] = Field(default_factory=dict, max_length=8,
                                      description="열 이름과 단위가 있는 표기값. 모든 회사에 같은 열 이름 사용.")
    rcept_no: str | None = Field(default=None, pattern=r"^[0-9]{14}$", description="후보를 판단한 DART 공시 접수번호")


    @model_validator(mode="before")
    @classmethod
    def accept_name(cls, value):
        return {"name": value} if isinstance(value, str) else value


class ScreeningFunnelQuery(FunnelInput):
    kind: Literal["screening_funnel"]
    title: Label = "조건별 종목 스크리닝"
    as_of: date | None = Field(default=None, description="스크리닝 자료 기준일")
    price_as_of: date | None = Field(default=None, description="시총 기준일. 생략하면 분석 기준일까지의 마지막 보관 거래일.")
    sources: list[Label] = Field(default_factory=list, max_length=12, description="단계별 집계에 사용한 자료명과 기간")
    stages: list[ScreenStage] = Field(min_length=2, max_length=30)
    candidates: list[ScreenCandidate] = Field(default_factory=list, validation_alias=AliasChoices("candidates", "final"), max_length=200,
                                               description="확인한 최종 후보. 시총은 서버가 조회한다.")

    @field_validator("sources", mode="before")
    @classmethod
    def accept_single_source(cls, value):
        return [value] if isinstance(value, str) else value

    @model_validator(mode="after")
    def check_populations(self):
        if self.as_of and self.price_as_of and self.price_as_of > self.as_of:
            raise ValueError("시가총액 기준일이 분석 기준일보다 늦습니다.")
        if self.stages[0].held:
            raise ValueError("첫 단계에는 조회 모집단 수만 입력하세요.")
        for previous, stage in zip(self.stages, self.stages[1:]):
            if stage.remaining + (stage.held or 0) > previous.remaining:
                raise ValueError("통과와 판단 보류 수가 직전 단계의 기업 수를 초과합니다.")
        if len(self.candidates) > self.stages[-1].remaining:
            raise ValueError("표시할 기업 수가 마지막 단계의 통과 수를 초과합니다.")
        codes = [row.ticker for row in self.candidates if row.ticker]
        if len(set(codes)) != len(codes) or len({r.name for r in self.candidates}) != len(self.candidates):
            raise ValueError("최종 후보에 중복 종목코드가 있습니다.")
        if self.as_of and any(row.rcept_no and row.rcept_no[:8] > self.as_of.strftime("%Y%m%d") for row in self.candidates):
            raise ValueError("분석 기준일 뒤에 접수한 공시가 포함되어 있습니다.")
        return self

    async def result(self):
        view = self.model_dump(mode="json")
        view["price_date"] = None
        cutoff = self.price_as_of or self.as_of
        for row in view["candidates"]:
            row["mktcap_krw"] = None
        if self.candidates and cutoff:
            for row in view["candidates"]:
                if not row["ticker"]:
                    try:
                        match = await resolve_company_query(row["name"])
                    except DART_EXTERNAL_ERRORS:
                        row["price_note"] = "회사명 조회 지연"
                        continue
                    if match.status == "exact" and match.selected and not (match.resolution or {}).get("inferred"):
                        row["ticker"] = match.selected.get("stock_code") or None
                    if not row["ticker"]:
                        row["price_note"] = (company_ambiguous_warning(row["name"], match.candidates)
                                             if match.candidates else company_not_found_warning(row["name"], listed_only=True))
            codes = [row["ticker"] for row in view["candidates"] if row["ticker"]]
            if codes:
                day, amounts = await asyncio.to_thread(closing_market_caps, codes, cutoff)
                view["price_date"] = day
                for row in view["candidates"]:
                    row["mktcap_krw"] = amounts.get(row["ticker"])
        lines = [f"{self.title} · {self.as_of or '분석 기준일 미입력'}", " → ".join(f"{s.label} {s.remaining:,}곳" for s in self.stages)]
        if self.candidates:
            lines.append(f"최종 후보 중 {len(self.candidates):,}곳 · 시가총액 기준 거래일 {view['price_date'] or '미확인'}")
            for row in view["candidates"]:
                cap = row["mktcap_krw"]
                lines.append(f"{row['name']} · 시가총액 " + (f"{cap:,}원" if cap is not None else row.get("price_note", "미확인")))
        return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))],
                              structured_content={"screening_funnel": view}, meta={"opm/screening-funnel": view})
