---
type: tool
title: quarterly_earnings
domain: action
scope: []
data_source: [DART 정기보고서]
related_disclosures: []
related_concepts: []
related_decisions: []
created: 2026-12-03
updated: 2026-12-03
---

# quarterly_earnings

회사의 분기별 매출과 영업이익을 한 축에서 짝지은 막대로 보여준다. 영업이익률을 물으면 매출 막대와 이익률 선으로 시작한다. 화면의 **비교 지표**에서 두 표시를 바꾸거나 **표**에서 같은 분기의 값을 읽을 수 있다.

| 입력 | 의미 |
|---|---|
| `company` | 회사명 또는 종목코드 |
| `metric` | 기본 `operating_profit`. 이익률 질문은 `operating_margin` |
| `year`, `years` | 마지막 사업연도와 조회 연수. 기본은 최근 공시 기준 3개 사업연도 |
| `consolidated` | 연결 기준이 기본이며 별도는 `false` |

기간·통화·누적 실적의 처리 기준은 [재무 지표](financial_metrics.md)를 따른다.
