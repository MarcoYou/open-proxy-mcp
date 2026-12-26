<h1 align="center">OpenProxy MCP</h1>

<p align="center">ChatGPT와 Claude에서 한국과 미국 상장사의 실적, 지분, 공시를 물어보고 근거 원문까지 확인하세요.<br>한국 상장사는 주총 안건과 의결권 분석도 받을 수 있습니다.</p>

<p align="center">
<a href="docs/readme/images/opm-analysis-banner-light-ko-motion.svg#gh-light-mode-only"><picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/images/opm-analysis-banner-light-ko.png">
  <img alt="AI가 공시 원문을 모아 재무 분석과 의결권 분석을 보여주는 흐름" src="docs/readme/images/opm-analysis-banner-light-ko-motion.svg">
</picture></a>
<a href="docs/readme/images/opm-analysis-banner-dark-ko-motion.svg#gh-dark-mode-only"><picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/images/opm-analysis-banner-dark-ko.png">
  <img alt="AI가 공시 원문을 모아 재무 분석과 의결권 분석을 보여주는 흐름" src="docs/readme/images/opm-analysis-banner-dark-ko-motion.svg">
</picture></a>
</p>

<div align="center">

[![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-green.svg)](https://modelcontextprotocol.io/)
[![Tools](https://img.shields.io/badge/tools-catalog-orange.svg)](#opm-tools)
[![Service guide](https://img.shields.io/badge/service-guide-blue.svg)](docs/RELEASE_NOTES.md)
[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

[English](docs/readme/README.en.md) · [简体中文](docs/readme/README.zh-CN.md)

[빠른 시작](#opm-start) · [무엇을 할 수 있나요?](#opm-capabilities) · [도구 목록](#opm-tools) · [사용 설명서 PDF](docs/manual/OpenProxy_사용설명서.pdf)

[데이터와 근거](docs/ARCHITECTURE.md) · [복사해서 쓰는 질문과 예약 예시](docs/routines/research-recipes.md)

</div>

<a name="opm-start"></a>

## 🚀 빠른 시작

이미 채팅 앱에 `open-proxy-mcp`가 있다면 **3단계**부터 시작하세요.

### 1. OpenDART 인증키 받기

[OpenDART 인증키 신청](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do)에서 무료 인증키를 발급받으세요. 이미 발급받았다면 OpenDART의 **인증키 신청/관리 → 인증키 관리**에서 복사할 수 있습니다.

### 2. 채팅 앱에 연결하기

아래 주소를 복사한 뒤 `YOUR_DART_KEY` 부분만 내 인증키로 바꾸세요. 완성한 주소는 앱의 **서버 URL** 칸에 붙여 넣습니다. 이름은 `open-proxy-mcp`, 인증 방식은 **없음**을 선택하세요.

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

#### <img src="docs/readme/images/chatgpt-icon.png" alt="" width="20" height="20"> [ChatGPT](https://chatgpt.com/plugins)

1. **+ → 사용자 지정 MCP 서버 추가**에서 이름과 서버 URL을 입력하세요. **인증 없음**을 선택하고 안내를 확인한 뒤 **플러그인으로 생성**을 누르고 설치하세요.
2. 설치한 뒤에는 평소처럼 질문하세요. ChatGPT는 웹 검색으로 답할 수도 있습니다. OPM의 공시 분석을 쓰고 싶다면 입력창에 `@`를 입력하고 **open-proxy-mcp**를 선택하세요.

#### <img src="docs/readme/images/claude-icon.png" alt="" width="20" height="20"> [Claude](https://claude.ai/plugins)

1. **추가 → 커스텀 커넥터 추가**에서 이름과 서버 URL을 입력하세요. **계속**을 누르고 로그인 없이 추가하세요.
2. 새 채팅 입력창의 **+ → 플러그인**에서 **open-proxy-mcp**를 켜세요.

### 3. 첫 질문하기

채팅창에 이렇게 물어보세요.

> 삼성전자의 부문별 매출 알려줘

미국 회사도 같은 방법으로 물어보세요.

> 엔비디아 분기별 매출이랑 영업이익 어떻게 변했어?

<a name="opm-questions"></a>
<a name="opm-capabilities"></a>

## 무엇을 할 수 있나요?

### 1. 재무제표 주석과 매출실적표를 읽을 수 있습니다

삼성전자처럼 사업이 여럿인 회사는 재무제표 주석에서 부문별 매출과 영업이익을 비교할 수 있습니다. 제품별 매출이나 수출 비중이 궁금하면 사업보고서 「사업의 내용」에 실린 매출표를 읽습니다. [매출 구분 자세히 보기](docs/features/business-details.md)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/images/samsung-segment-chat.jpg">
  <img src="docs/readme/images/samsung-segment-chat-full.webp" alt="삼성전자 2025년 DX·DS 부문 매출과 영업이익을 비교한 Claude 채팅 화면">
</picture>

[삼성전자 사업보고서](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820)

<details>
<summary>질문 예시</summary>

- [HD현대일렉트릭 2025년 제품별 매출이 어떻게 돼?](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260316000940)
- [삼성전자 2025년 DX랑 DS 부문 매출과 영업이익이 각각 얼마야?](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820)
- [주성엔지니어링 2025년 수출 비중 얼마야?](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260318000323)

주성엔지니어링의 2025년 연결 매출실적표를 보면 전체 매출 310,693백만원 중 수출이 200,856백만원으로 **64.6%**입니다.

</details>

### 2. 별도 조회 API가 없는 공시도 읽을 수 있습니다

OpenDART가 항목별로 제공하지 않는 내용은 지원하는 공시의 본문과 표에서 읽습니다. 주식양수도 계약은 계약 전 지분과 이행 예정 지분을, 정관 변경안은 조항별 신구 문구와 함께 표결하는 안건을 보여줍니다.

<details>
<summary>질문 예시</summary>

- [위메이드 주식양수도 계약이 끝나면 누가 최대주주가 돼? 지분은 얼마나 바뀌어?](docs/features/ownership.md)
- [HD한국조선해양은 작년 말에 수주잔고가 얼마나 남아 있었어?](docs/features/business-details.md)

> 계약을 공시한 시점에 박관호의 지분은 **39.33%**, 네오펄스㈜는 **0.92%**였습니다. 공시대로 계약을 이행하면 각각 **0%**와 **40.25%**가 됩니다. 비교 도넛에서 주주를 누르면 양쪽에서 같은 주주가 강조됩니다. [계약 공시 원문](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260630900888)

</details>

### 3. 실적과 주가를 비교할 수 있습니다

확정 실적, 잠정 발표, 시장 추정치를 구분해 읽고 영업이익의 흐름을 살펴볼 수 있습니다. 같은 기간의 주가 수익률을 코스피와 비교하거나 현재 PER이 과거 어느 수준이었는지도 볼 수 있습니다.

여러 회사를 한 번에 물으면 화면 하나에 모아 보여 줍니다. 목록에서 회사를 고르면 그 회사의 차트가 열립니다.

<details>
<summary>질문 예시</summary>

- [SK하이닉스 영업이익은 지난 3년간 얼마나 늘었어?](docs/features/financials.md)
- [삼성전자, SK하이닉스, 한미반도체 분기 실적을 비교해줘.](wiki/tools/quarterly_earnings.md)
- [삼성전자 지금 PER이 지난 3년에 비해 높은 편이야?](docs/features/price_multiple_data.md)
- [지난 1년 삼성전자랑 SK하이닉스 중 누가 더 올랐어? 코스피랑도 비교해줘.](wiki/tools/compare_stock_returns.md)

</details>

### 4. 미국 기업의 실적과 SEC 공시를 볼 수 있습니다

분기 실적과 주가는 차트와 표로 봅니다. 숫자의 근거를 물으면 해당 분기의 공시 원문을 열고, 경영진 분석이나 재무제표 주석은 필요한 부분만 읽습니다. 내부자 거래, 대량보유, 기관투자자의 보유 종목은 표로 정리합니다.

어느 회사인지 몰라도 양식이나 본문에 나온 말로 전체 회사의 공시를 찾을 수 있습니다.

<details>
<summary>질문 예시</summary>

- [엔비디아 경영진이 실적 변화를 어떻게 설명했고, 젠슨 황 지분은 어떻게 바뀌었어?](wiki/tools/us_filings.md)
- [애플 매출 주석에서 아이폰과 서비스 매출을 보여줘.](wiki/tools/us_filings.md)
- [웰스파고 연차보고서의 경영진 분석을 보여줘.](wiki/tools/us_filings.md)
- [TSMC가 최근에 낸 공시는 무슨 내용이야?](wiki/tools/us_filings.md)
- [알파벳 A·B·C주는 배당과 자사주 매입이 어떻게 달라?](wiki/tools/us_filings.md)
- [SK하이닉스를 언급한 8-K를 찾아줘.](wiki/tools/us_filings.md)
- [이번 주에 S-1을 낸 회사는 어디야?](wiki/tools/us_filings.md)

</details>

### 5. 주요 주주의 지분과 주주환원을 확인할 수 있습니다

최대주주 본인의 지분과 특수관계인을 포함한 지분을 구분합니다. 주주환원은 현금배당, 자사주 취득, 실제 소각을 나눠 볼 수 있습니다.

<details>
<summary>질문 예시</summary>

- [삼성전자 보통주 한 주를 2025년 내내 갖고 있었다면 배당금이 얼마야?](docs/features/shareholder-return.md)
- [현대차가 작년에 사들인 자사주는 얼마나 되고, 실제로 몇 주를 소각했어?](docs/features/shareholder-return.md)

</details>

### 6. IR 자료와 밸류업 계획의 원본을 열 수 있습니다

회사가 발표한 실적 자료와 기업가치 제고 계획을 찾아 PDF 원본을 열고, 궁금한 내용이 있는 쪽을 읽습니다. 자료를 공개하지 않거나 찾지 못한 회사는 그렇다고 알려 드립니다.

<details>
<summary>질문 예시</summary>

- [한미약품 2026년 3분기 IR 자료를 줘.](wiki/tools/ir_materials.md)
- [삼성증권 기업가치 제고계획을 보여줘.](wiki/tools/value_up.md)

</details>

<a name="여러-회사의-의결권을-비교하려면"></a>

### 7. 여러 회사의 주총 안건과 의결권 권고를 비교할 수 있습니다

정기·임시주총과 판단 기준을 지정하면 안건별 찬성·반대·검토 권고 초안을 받습니다. 비교표에서 반대 권고가 있는 회사만 고르거나 빨간 반대 숫자를 눌러 해당 안건과 이유를 볼 수 있습니다. 회사별 집계와 안건별 근거는 엑셀로 저장할 수 있습니다.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/images/korea-zinc-agm-chat.jpg">
  <img src="docs/readme/images/korea-zinc-agm-chat-full.webp" alt="고려아연 2026년 정기주총의 주요 쟁점 안건과 표결 결과를 정리한 Claude 채팅 화면">
</picture>

[고려아연 정기주총 결과 공시](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260325800010)

<details>
<summary>질문 예시</summary>

- [삼성전자 올해 정기주총에 어떤 안건이 올라왔고 결과는 어땠어?](docs/features/meeting-agenda.md)
- [삼성전자랑 SK하이닉스 올해 정기주총에서 반대를 권고할 만한 안건이 있었어? 이유도 알려줘.](docs/features/proxy-voting.md)

</details>

### 8. 시장 전체에서 주목할 공시를 찾을 수 있습니다

기간을 정해 공급계약, 자사주 소각, 생산중단 등을 공시한 회사를 찾을 수 있습니다. 회사별 공시 원문에서 계약금액이나 소각 주식 수도 확인할 수 있습니다.

<details>
<summary>질문 예시</summary>

- [이번 주 공급계약을 공시한 회사는 어디야? 계약금액이랑 같이 보여줘.](wiki/tools/screener.md)
- [이번 달 자사주 소각을 공시한 회사들만 모아줘.](wiki/tools/screener.md)

</details>

---

<a name="opm-tools"></a>

## 도구 목록

도구 이름을 외울 필요는 없습니다. 평소처럼 질문하면 AI가 알맞은 도구를 고릅니다. 도구마다 답할 수 있는 내용은 [도구 안내](wiki/tools/README.md)에서 볼 수 있습니다.

| 하고 싶은 일 | 주로 쓰는 도구 |
|---|---|
| 회사와 최근 공시 찾기 | [`company`](wiki/tools/company.md), [`screener`](wiki/tools/screener.md) |
| 공시 원문 읽기 | `filing_section`, [`evidence`](wiki/tools/evidence.md) |
| 실적과 사업 내용 보기 | [`financial_metrics`](wiki/tools/financial_metrics.md), [`quarterly_earnings`](wiki/tools/quarterly_earnings.md), [`provisional_earnings`](wiki/tools/provisional_earnings.md), [`business_details`](wiki/tools/business_details.md) |
| 주가와 밸류에이션 비교하기 | [`trading_data`](wiki/tools/trading_data.md), [`price_multiple_data`](wiki/tools/price_multiple_data.md), [`forward_estimates_data`](wiki/tools/forward_estimates_data.md), [`compare_stock_returns`](wiki/tools/compare_stock_returns.md) |
| 미국 기업 보기 | [`us_market`](wiki/tools/us_market.md), [`us_filings`](wiki/tools/us_filings.md) |
| 지분과 지배구조 확인하기 | [`ownership_structure`](wiki/tools/ownership_structure.md), [`corp_gov_report`](wiki/tools/corp_gov_report.md), [`director_board`](wiki/tools/director_board.md) |
| 배당과 자사주 확인하기 | [`dividend_disclosure`](wiki/tools/dividend_disclosure.md), [`treasury_share`](wiki/tools/treasury_share.md), [`shareholder_commitment`](wiki/tools/shareholder_commitment.md) |
| IR·밸류업 자료 열기 | [`ir_materials`](wiki/tools/ir_materials.md), [`value_up`](wiki/tools/value_up.md) |
| 주총 안건과 의결권 검토하기 | [`meeting_agenda`](wiki/tools/meeting_agenda.md), [`shareholder_meeting_results`](wiki/tools/shareholder_meeting_results.md), [`proxy_advice_portfolio`](wiki/tools/proxy_advice_portfolio.md) |
| 계약, 증자, 분쟁, 위험 살피기 | [`order_contracts`](wiki/tools/order_contracts.md), [`dilutive_issuance`](wiki/tools/dilutive_issuance.md), [`corporate_deals`](wiki/tools/corporate_deals.md), [`proxy_contest`](wiki/tools/proxy_contest.md), [`risk_events`](wiki/tools/risk_events.md) |

### 기존 설치와 연결

채팅 앱에 등록한 OpenProxy 주소와 OpenDART 키는 그대로 쓸 수 있습니다. 직접 설치해 쓰던 버전은 [마지막 공개 서버 소스](https://github.com/MarcoYou/open-proxy-mcp/tree/8e71f134a5dab18fefed8de2fad7613d9b7516a0)에서 확인할 수 있습니다. [Glama의 기존 소스 목록](https://glama.ai/mcp/servers/MarcoYou/open-proxy-mcp)도 이 공개 배포본 계열을 가리킵니다. 현재 운영 기능은 위의 원격 MCP 주소에서 제공합니다.

### 저작권과 라이선스

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](LICENSE)

상업적 사용은 별도 라이선스 계약이 필요합니다. [문의](mailto:gunhoqw20@gmail.com)
