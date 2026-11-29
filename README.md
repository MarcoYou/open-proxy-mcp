# OpenProxy MCP

OpenProxy는 한국 상장사의 공시를 채팅에서 읽고 비교할 수 있게 해 주는 도구입니다. ChatGPT나 Claude에 연결하고 회사 이름과 궁금한 점을 말하면, 실적과 지분 변화부터 주주총회 안건까지 관련 자료를 찾아 근거가 된 공시와 함께 보여줍니다.

<a name="-빠른-시작"></a>

<details>
<summary>처음 사용한다면 · 내 AI에 연결하기</summary>

[OpenDART](https://opendart.fss.or.kr/)에서 무료 인증키를 발급받으세요. 사용하는 AI의 커넥터 설정에서 이름을 `open-proxy-mcp`로 지정하고, 아래 주소의 `YOUR_DART_KEY`를 인증키로 바꿔 넣으세요. 키가 포함된 주소는 커넥터 설정에만 입력하세요.

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

새 채팅에서 “삼성전자 최근 공시 세 건 보여줘”라고 물어 연결을 확인하세요.

[Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) · [ChatGPT](https://developers.openai.com/api/docs/guides/developer-mode) · [Perplexity](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors.html)

</details>

## 무엇이 궁금하세요?

<details>
<summary>이 회사는 어디서 돈을 벌고, 실적은 어떻게 달라졌어?</summary>

> 한화솔루션은 어느 사업에서 매출이 가장 많이 나와? 최근 3년 영업이익도 같이 보여줘.

사업부문별 매출과 이익을 보고, 확정 실적과 향후 추정치를 구분해 비교할 수 있습니다.

[사업부문 읽기](docs/features/business-details.md) · [재무제표와 실적](docs/features/financials.md)

</details>

<details>
<summary>주가는 과거에 비해 비싸? 수익률은 시장보다 높았어?</summary>

> 네이버 PER이 과거에 비해 높은 편이야? 지난 1년 수익률도 코스피와 비교해줘.

이익·자산 대비 주가 수준을 살펴보고 같은 기간의 종목·지수 수익률을 비교할 수 있습니다.

[가치평가 지표](docs/features/price_multiple_data.md)

</details>

<details>
<summary>누가 얼마나 보유하고, 주주에게 얼마나 돌려줬어?</summary>

> 위메이드 주식양수도 전후 지분이 어떻게 바뀌어?

계약 전과 이행 예정 지분을 나란히 보고, 주주를 누르면 두 도넛에서 같은 주주가 강조됩니다. 배당과 자사주 매입·소각도 회사별로 확인할 수 있습니다.

[지분 변화](docs/features/ownership.md) · [배당과 주주환원](docs/features/shareholder-return.md)

</details>

<a name="여러-회사의-의결권을-비교하려면"></a>

<details>
<summary>이번 주총에서 어떤 안건을 살펴봐야 해?</summary>

> 캠시스랑 덴티움 임시주총 의결권 분석해줘.

회사별 반대 숫자를 누르면 안건과 판단 근거가 펼쳐집니다. 정관이 바뀐 경우 조항별 신구 문구와 함께 표결한 안건도 확인할 수 있습니다.

[의결권 비교와 엑셀 저장](docs/features/proxy-voting.md) · [안건과 정관 변경](docs/features/meeting-agenda.md)

</details>

<details>
<summary>최근 공시에서 눈여겨볼 변화가 있어?</summary>

> 이번 주 공시에서 경영권 분쟁 신호가 나온 회사가 있어?

공개매수, 의결권 대리행사 권유, 소송 같은 사건을 찾아 회사와 공시일을 확인하고 원문을 열어볼 수 있습니다.

[경영권 분쟁 공시 읽기](docs/features/control-contest.md)

</details>

<details>
<summary>도구 목록과 프로젝트 정보</summary>

총 33개 도구

| 분류 | 도구 | 역할 |
|---|---|---|
| 🏢 회사 찾기 | [`company`](wiki/tools/company.md) | 회사 식별 + 최근 공시 목록 — 모든 분석의 출발점 |
| 🔔 공시 스캔·검토 | [`screener`](wiki/tools/screener.md), [`governance_screen`](wiki/tools/governance_screen.md) | 전체시장 공시 디제스트·업종별 흐름 · 지정 기업 거버넌스 검토 순서(파일럿) |
| 🗳️ 주주총회·의결권 | [`proxy_advice_portfolio`](wiki/tools/proxy_advice_portfolio.md), [`shareholder_meeting_notice`](wiki/tools/shareholder_meeting_notice.md), [`shareholder_meeting_results`](wiki/tools/shareholder_meeting_results.md), [`proxy_guideline`](wiki/tools/proxy_guideline.md) | 소집공고(전)·결과(후) · 판단 기준 문서 원문 |
| 💰 지분·재무·지배구조 | [`ownership_structure`](wiki/tools/ownership_structure.md), [`financial_metrics`](wiki/tools/financial_metrics.md), [`provisional_earnings`](wiki/tools/provisional_earnings.md), [`business_details`](wiki/tools/business_details.md), [`asset_holdings`](wiki/tools/asset_holdings.md), [`price_multiple_data`](wiki/tools/price_multiple_data.md), [`forward_estimates_data`](wiki/tools/forward_estimates_data.md), [`trading_data`](wiki/tools/trading_data.md), [`performance_analysis`](wiki/tools/performance_analysis.md), [`corp_gov_report`](wiki/tools/corp_gov_report.md), [`director_board`](wiki/tools/director_board.md) | 지분 구조 · 확정/잠정 실적 · 사업의 내용 · 자산주 · PER/PBR · 컨센서스·추정치 변화 · 시세·지수·금리 · 수익률·위험·기여 · 지배구조보고서 · 이사회 |
| 🎁 주주환원·자본 | [`dividend_disclosure`](wiki/tools/dividend_disclosure.md), [`dividend_data`](wiki/tools/dividend_data.md), [`treasury_share`](wiki/tools/treasury_share.md), [`value_up`](wiki/tools/value_up.md), [`shareholder_commitment`](wiki/tools/shareholder_commitment.md), [`corporate_restructuring`](wiki/tools/corporate_restructuring.md), [`dilutive_issuance`](wiki/tools/dilutive_issuance.md) | 배당 공시·시계열 · 자기주식 · 밸류업 · 약속 대 이행 · 합병/분할 · 증자/CB/BW/감자 |
| ⚔️ 분쟁·거래·리스크 | [`proxy_contest`](wiki/tools/proxy_contest.md), [`corporate_deals`](wiki/tools/corporate_deals.md), [`order_contracts`](wiki/tools/order_contracts.md), [`risk_events`](wiki/tools/risk_events.md), [`financial_notes`](wiki/tools/financial_notes.md), [`director_news`](wiki/tools/director_news.md) | 경영권 분쟁 신호 · 지분 인수/매각 · 수주·공급계약 · [리스크 사건](docs/features/risk-events.md) · 금융사 주석 · 이사 후보 뉴스 |
| 🔗 근거·참조 | [`evidence`](wiki/tools/evidence.md), [`law_lookup`](wiki/tools/law_lookup.md) | 접수번호 → 원문 열람 주소 · 정관↔법령 양방향 조회(DART API 0회) |

[![Release](https://img.shields.io/badge/release-v3.0.0-blue.svg)](docs/RELEASE_NOTES.md)

이용 조건과 상업적 사용 문의는 [라이선스](LICENSE)를, 보안 문제 제보는 [보안 안내](SECURITY.md)를 참고하세요. 의결권 권고는 사람이 원문을 확인하고 판단하기 위한 초안입니다.

gunhoqw20@gmail.com

</details>

[사용 설명서 PDF](docs/manual/OpenProxy_사용설명서.pdf) · [English](docs/readme/README.en.md) · [简体中文](docs/readme/README.zh-CN.md)
