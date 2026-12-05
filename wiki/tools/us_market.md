---
type: tool
title: us_market
domain: action
scope: [us_financials, us_price]
data_source: [Yahoo Finance, SEC EDGAR, FRED]
related_disclosures: []
related_concepts: []
related_decisions: [미국-실적-출처]
created: 2026-12-05
updated: 2026-12-05
---

# us_market

미국 상장기업의 분기 매출·영업이익, 주가·지수·미국 국채 수익률을 질문 시점에 조회해 숫자와 차트를 한 응답으로 제공한다. **표**를 누르면 같은 관측값의 날짜와 단위를 볼 수 있다. 조회한 시계열은 DB에 적재하지 않는다.

| 질문 | 조회 |
|---|---|
| 엔비디아의 분기 실적은 어떻게 변했어? | `company=NVDA`, `scope=us_financials`. 분기 매출과 영업이익을 보고 통화로 표시한다. |
| 미국 10년물 금리는 지금 얼마야? | `company=^TNX`, `scope=us_price`. Yahoo의 최근 거래일 수익률을 퍼센트로 표시한다. |

시세·금리의 거래 중 관측값은 바뀔 수 있다. 재무 표의 날짜는 원천의 분기 표기이며 SEC와 대조한 행은 회사의 실제 결산일을 표시한다. 보고 통화가 여러 개면 차트에는 최근 분기와 같은 통화의 값만 표시하고 표에는 각 행의 통화를 표시한다. 기간과 주기 등 입력 규칙은 [trading_data](trading_data.md)를 참고한다.

기본 source=auto는 요청 기간 전체에서 빠진 분기와 금액을 같은 응답에 SEC 공시로 보완한다. 이미 확인한 분기 금액은 보충 첨부 조회가 지연돼도 표시한다. Yahoo 조회가 실패해도 SEC에서 확인된 분기 손익은 차트와 표로 표시하고 숫자별 출처를 밝힌다. 4분기는 실적발표 첨부의 분기 금액을 우선한다. 단독 금액이 없으면 같은 통화·회계연도·계정의 연간 금액에서 9개월 누적 금액을 빼고 두 공시를 표시한다. 시세는 일시적인 통신·서버 오류가 발생하면 Yahoo의 다른 시세 서버에 다시 요청한다. 국채 시세 조회가 실패하면 같은 기간의 연준 고정만기 공표 금리를 FRED 지표명과 관측일로 구분해 표시한다. 조회를 복구하지 못한 경우 위젯에 이유가 표시된다. source=yahoo는 Yahoo 기준이다. as_of로 과거 시점을 주면 그날까지 공개된 분기 손익을 확인한다. [출처 선택 기준](../decisions/미국-실적-출처.md) · [공시와 발표 첨부 열기](us_filings.md)
