---
type: tool
title: us_filings
domain: action
scope: [recent, delay, earnings, document]
data_source: [SEC EDGAR]
related_disclosures: [미국-실적공시]
related_concepts: []
related_decisions: [미국-실적-출처]
created: 2026-12-05
updated: 2026-12-05
---

# us_filings

미국 회사가 무엇을 공시했는지, 실적 숫자가 나온 원문은 무엇인지 찾는다. 분기 추이·채권 수익률을 묻는 첫 질문은 [us_market](us_market.md), 물가·정책금리 시계열은 [trading_data](trading_data.md)가 맡는다.

| 입력 | 동작 |
|---|---|
| company | 미국 티커, SEC 등록 영문명, 주요 회사의 한글 별칭 또는 CIK |
| topic | recent는 주요 공시 목록, delay는 지연 신고 사유, earnings는 분기 손익과 근거, document는 지정한 공시 본문·첨부 |
| period_end, as_of | 실제 결산일과 공개 기준일. YYYY-MM-DD 또는 YYYYMMDD |
| accession | 앞선 응답에서 얻은 SEC 공시번호. 지정한 회사에 속한 문서만 조회 |

“엔비디아 분기보고서 왜 늦었어?”는 제출일·원문·회사 설명을 함께 읽는다. “그 영업이익은 어디에 나와?”는 직전 답의 회사·결산일과 가능한 경우 공시번호를 전달한다. earnings는 표에 항목별 통화·금액·출처·제출일·링크를 표시한다. 원문을 특정할 수 없는 항목은 확인 가능한 범위만 표시한다.

### 외부 호출

회사 식별, 제출 목록, 표준 재무 수치 또는 선택된 문서와 첨부를 요청 시 조회한다. 제출 목록의 오래된 기록은 추가 페이지를 조회할 수 있다. 실적 첨부 검사는 후보 공시 최대 두 건과 각 공시의 HTML 첨부 최대 두 건을 사용한다. 제한·접근 거절·일시 오류는 정상적인 빈 결과와 구분한다. [SEC API 안내](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
