"""한국은행 ECOS 계열과 OPM에서 쓰는 단위. 월별 산업생산은 계절조정 계열이다."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Series:
    label: str
    table: str
    items: tuple[str, ...]
    cycle: str
    unit: str
    aliases: tuple[str, ...]


SERIES = {
    "usdkrw": Series("원/달러 환율", "731Y001", ("0000001",), "D", "원", ("원달러", "환율", "달러", "원/미국달러")),
    "ktb3": Series("국고채 3년", "817Y002", ("010200000",), "D", "연%", ("국채3년", "국고채3년물")),
    "ktb10": Series("국고채 10년", "817Y002", ("010210000",), "D", "연%", ("국채10년", "국고채10년물")),
    "corp3aa": Series("회사채 3년 AA-", "817Y002", ("010300000",), "D", "연%", ("회사채3년", "회사채AA-")),
    "exports": Series("통관 수출금액", "901Y118", ("T002",), "M", "천불", ("수출", "수출금액")),
    "cpi": Series("소비자물가 총지수", "901Y009", ("0",), "M", "2020=100", ("소비자물가", "물가", "소비자물가지수")),
    "production": Series("전산업생산지수(농림어업 제외·계절조정)", "901Y033", ("A00", "2"), "M", "2020=100",
                         ("산업생산", "산업생산지수", "전산업생산", "전산업생산지수")),
}
SPREAD = "credit_spread"
SPREAD_LABEL = "회사채 금리차(AA- 3년 − 국고채 3년)"


def resolve(name: str) -> str | None:
    def normal(text: str) -> str:
        return "".join(text.lower().split()).replace("/", "")

    key = normal(name)
    if key in {normal(s) for s in (SPREAD, SPREAD_LABEL, "회사채 금리차", "신용스프레드", "회사채 스프레드")}:
        return SPREAD
    return next((code for code, series in SERIES.items() if key in
                 {normal(s) for s in (code, series.label, *series.aliases)}), None)
