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
updated: 2026-12-06
---

# display_chart

분기별 실적 변화를 물으면 [분기 실적](quarterly_earnings.md)에서 곧바로 금액 비교가 열린다. 화면 안에서 이익률로 전환할 수 있다.

주총 안건과 주주제안, 정관 변경, 종목과 지수 수익률, 분기 영업이익률, 연간 현금흐름·차입금은 회사와 조회 조건을 보내면 한 번의 호출로 화면이 열린다. 분기 매출과 영업이익 금액은 같은 축의 짝지은 막대로 비교한다. 분기 매출과 이익률은 양쪽 축에 표시한다. 연간 ROE는 annual_roe, 여러 종목 비교는 compare_stock_returns를 사용한다.

“삼성전자 주당배당금 추이를 그려줘”라고 물으면 배당 도구가 차트를 준비한다. 반환된 `display.view_id`로 이 도구를 호출하면 채팅에 차트와 근거 표가 열린다. 주총 안건표·정관 신구대조·의결권 보고서도 같은 방식으로 열린다.

일반 조회, 누락 안내, 입력 오류에 대한 답변은 채팅 본문으로 전달한다. 화면 번호는 같은 연결에서 잠시 유효하다.

## 기업 간 투자·구매 관계도

회사 이름만 있으면 [기업 간 자금 흐름](company_money_flows.md)으로 상대방을 찾고 위젯을 연다. 선택한 근거로 추가 관계도를 구성할 때는 이번 질문에서 확인한 공시와 회사 발표를 그림으로 표시한다. `edges`, `as_of`, `focus`를 도구에 직접 전달한다. 기존 `query.kind=contract_flow` 형식도 지원한다. 회사나 거래 내역을 미리 채우지 않는다. 조회 기준일 `as_of`와 거래별 `edges`를 입력한다. 각 선은 지급자(`payer`)에서 수취인(`recipient`)을 향하며, 선택하면 조건(`terms`), 원문 공개일(`source_date`), 근거 링크(`source_url`)가 열린다. 서비스 대금은 구매자에서 공급자로 향한다. 회사는 한 번씩 표시하며 중심 회사는 `focus`로 지정한다. 회사를 선택하면 그 회사를 중심으로 다시 배치한다. 같은 방향과 상태의 거래가 여러 건이면 상세에서 개별 계약을 선택한다. 중심 회사와 직접 거래하는 주요 주체를 먼저 표시한다. 금액 표시를 끄거나 전체 관계로 넓힐 수 있다. 표로 전환해도 선택한 범위를 유지한다. 배정액과 거래 종결의 출처가 다르면 추가 근거(`supporting_source_url`)도 함께 연다. 매출 인식만 확인된 건은 `recognized_revenue`로 표시한다.

집행한 현금은 `cash`, 주식 등 비현금 교부는 `noncash`, 투자 약정은 `investment_commitment`, 구매 한도·주문은 `purchase_commitment`, 의향서는 `intent`, 조건부 보증은 `guarantee`다. `customer`는 공시에서 확인한 고객 관계, `debt_issued`는 발행을 마친 채권을 뜻한다. `amount`에는 원문 통화와 상한 여부를 적는다. 공개되지 않은 개별 금액은 비워 두고 공동투자 총액은 조건에만 적는다. 계약액과 그 계약의 지급액은 합산하지 않는다.

제품 공급망은 [공급망](supply_chain.md) 또는 같은 위젯의 `query.kind="supply_chain"`에 회사·품목을 전달한다.
