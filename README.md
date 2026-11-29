<h1 align="center">OpenProxy MCP</h1>

<p align="center">ChatGPT와 Claude에서 한국 상장사의 실적, 지분, 주총 안건을 물어보고 근거 공시까지 확인하세요.</p>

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

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-green.svg)](https://modelcontextprotocol.io/)
[![Tools](https://img.shields.io/badge/tools-33-orange.svg)](#opm-tools)
[![Release](https://img.shields.io/badge/release-v3.0.0-blue.svg)](docs/RELEASE_NOTES.md)
[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

[English](docs/readme/README.en.md) · [简体中文](docs/readme/README.zh-CN.md)

[빠른 시작](#opm-start) · [질문 예시](#opm-questions) · [도구 목록](#opm-tools) · [사용 설명서 PDF](docs/manual/OpenProxy_사용설명서.pdf)

</div>

<a name="opm-start"></a>

## 🚀 빠른 시작

1. [OpenDART](https://opendart.fss.or.kr/)에서 무료 인증키를 발급받으세요.
2. 아래 주소의 `YOUR_DART_KEY`를 발급받은 키로 바꾸세요. 연결 이름은 `open-proxy-mcp`, 인증은 **없음**으로 설정하세요. 키가 들어간 주소는 연결 설정에만 입력하세요.

   ```text
   https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
   ```

3. 새 채팅에서 기존 연결을 선택하고 “삼성전자 최근 공시 세 건 보여줘”라고 물어보세요. 회사명과 공시 목록이 나오면 연결된 것입니다.

<details>
<summary>서비스별 연결 방법</summary>

- [ChatGPT](https://developers.openai.com/api/docs/guides/custom-mcp-server) — `Plugins → + → Add custom MCP server`. 플러그인으로 생성한 뒤 설치하고, 새 채팅에서 `@`로 선택하세요.
- [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) — `Customize → Connectors → + Add → Add custom connector`. 추가한 뒤 새 채팅의 `+ → 커넥터`에서 켜세요.
- [Perplexity](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors) — `Plugins → Add custom → Add MCP connector → Remote`. 전송 방식은 Streamable HTTP로 설정하고 저장하세요.

</details>

<a name="opm-questions"></a>

## 질문 예시

### 사업·실적

- [한화솔루션은 어느 사업에서 매출이 가장 많이 나와?](docs/features/business-details.md)
- [삼성전자 영업이익은 지난 3년간 어떻게 변했어?](docs/features/financials.md)

### 주가·수익률

- [네이버 PER은 과거에 비해 높은 편이야?](docs/features/price_multiple_data.md)
- [삼성전자 1년 수익률은 코스피와 비교하면 어때?](wiki/tools/performance_analysis.md)

### 지분·주주환원

- [위메이드 주식양수도 전후 지분은 어떻게 달라져?](docs/features/ownership.md)
- [현대차는 작년에 배당과 자사주 소각으로 얼마를 주주에게 돌려줬어?](docs/features/shareholder-return.md)

<a name="여러-회사의-의결권을-비교하려면"></a>

### 주총·의결권

- [캠시스랑 덴티움 임시주총에서 반대할 만한 안건은 뭐야?](docs/features/proxy-voting.md)
- [캠시스 정관은 뭐가 바뀌고 어떤 조항을 같이 표결했어?](docs/features/meeting-agenda.md)

### 공시·리스크

- [이번 주 경영권 분쟁 신호가 나온 회사는 어디야?](docs/features/control-contest.md)
- [최근 한 달 동안 생산중단을 공시한 회사는 어디야?](docs/features/risk-events.md)

<details>
<summary>답변 예시 · 위메이드 주식양수도</summary>

계약을 공시한 시점에 박관호의 지분은 **39.33%**, 네오펄스㈜는 **0.92%**였습니다. 공시대로 계약을 이행하면 각각 **0%**와 **40.25%**가 됩니다. 비교 도넛에서 주주를 누르면 양쪽에서 같은 주주가 강조됩니다. [계약 공시 원문](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260630900888)

</details>

---

<a name="opm-tools"></a>

<details>
<summary>어떤 도구를 쓸 수 있어?</summary>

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

</details>

### 저작권과 라이선스

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](LICENSE)

상업적 사용은 별도 라이선스 계약이 필요합니다. [문의](mailto:gunhoqw20@gmail.com)
