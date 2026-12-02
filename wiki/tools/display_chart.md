---
type: tool
title: display_chart
domain: action
scope: []
data_source: [선택한 조회 도구]
related_disclosures: []
related_concepts: []
related_decisions: []
created: 2026-11-30
updated: 2026-12-03
---

# display_chart

분기별 실적 변화를 물으면 [분기 실적](quarterly_earnings.md)에서 곧바로 금액 비교가 열린다. 화면 안에서 이익률로 전환할 수 있다.

주총 안건과 주주제안, 정관 변경, 종목과 지수 수익률, 분기 영업이익률, 연간 현금흐름·차입금은 회사와 조회 조건을 보내면 한 번의 호출로 화면이 열린다. 분기 매출과 영업이익 금액은 같은 축의 짝지은 막대로 비교한다. 분기 매출과 이익률은 양쪽 축에 표시한다. 연간 ROE는 annual_roe, 여러 종목 비교는 compare_stock_returns를 사용한다.

“삼성전자 주당배당금 추이를 그려줘”라고 물으면 배당 도구가 차트를 준비한다. 반환된 `display.view_id`로 이 도구를 호출하면 채팅에 차트와 근거 표가 열린다. 주총 안건표·정관 신구대조·의결권 보고서도 같은 방식으로 열린다.

일반 조회, 누락 안내, 입력 오류에 대한 답변은 채팅 본문으로 전달한다. 화면 번호는 같은 연결에서 잠시 유효하다.
