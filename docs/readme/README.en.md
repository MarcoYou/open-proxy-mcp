<h1 align="center">OpenProxy MCP</h1>

<p align="center">Ask ChatGPT or Claude about a Korean listed company’s earnings, ownership or shareholder meetings, and check the filings behind the answer.</p>

<p align="center">
<a href="images/opm-analysis-banner-light-en-motion.svg#gh-light-mode-only"><picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/opm-analysis-banner-light-en.png">
  <img alt="AI turns source filings into financial analysis and proxy voting analysis." src="images/opm-analysis-banner-light-en-motion.svg">
</picture></a>
<a href="images/opm-analysis-banner-dark-en-motion.svg#gh-dark-mode-only"><picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/opm-analysis-banner-dark-en.png">
  <img alt="AI turns source filings into financial analysis and proxy voting analysis." src="images/opm-analysis-banner-dark-en-motion.svg">
</picture></a>
</p>

<div align="center">

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-green.svg)](https://modelcontextprotocol.io/)
[![Tools](https://img.shields.io/badge/tools-33-orange.svg)](#opm-tools)
[![Release](https://img.shields.io/badge/release-v3.0.0-blue.svg)](../RELEASE_NOTES_ENG.md)
[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

[한국어](../../README.md) · [简体中文](README.zh-CN.md)

[Quick Start](#opm-start) · [Questions to ask](#opm-questions) · [Tool index](#opm-tools) · [User guide PDF](../manual/OpenProxy_User_Guide.pdf)

</div>

<a name="opm-start"></a>

## 🚀 Quick Start

1. Get a free API key from [OpenDART](https://opendart.fss.or.kr/).
2. Replace `YOUR_DART_KEY` in the URL with your key. Name the connection `open-proxy-mcp` and choose **no authentication**. Enter the URL with your key only in the connection settings.

   ```text
   https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
   ```

3. Select the connection in a new chat and ask “Show me Samsung Electronics’ three most recent filings.” Look for the company name and a list of filings.

<details>
<summary>Connect your chat app</summary>

- [ChatGPT](https://developers.openai.com/api/docs/guides/custom-mcp-server) — `Plugins → + → Add custom MCP server`. Create and install the plugin, then select it with `@` in a new chat.
- [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) — `Customize → Connectors → + Add → Add custom connector`. Add it, then enable it under `+ → Connectors` in a new chat.
- [Perplexity](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors) — `Plugins → Add custom → Add MCP connector → Remote`. Select Streamable HTTP and save.

</details>

<a name="opm-questions"></a>

## Questions to ask

### Business and earnings

- [Which Hanwha Solutions business generates the most revenue?](../features/en/business-details.md)
- [How has Samsung Electronics’ operating profit changed over the past three years?](../features/en/financials.md)

### Valuation and returns

- [Is NAVER’s P/E high compared with its own history?](../features/en/price_multiple_data.md)
- [How did Samsung Electronics perform against KOSPI over the past year?](../../wiki/tools/performance_analysis.md)

### Ownership and shareholder returns

- [How will Wemade’s ownership change under its share transfer agreement?](../features/en/ownership.md)
- [How much did Hyundai Motor return to shareholders through dividends and share cancellations last year?](../features/en/shareholder-return.md)

<a name="compare-voting-recommendations-across-companies"></a>

### Meetings and voting

- [Which items at the Cammsys and Dentium extraordinary meetings warrant an AGAINST vote?](../features/en/proxy-voting.md)
- [What changed in the Cammsys charter, and which clauses were voted on together?](../features/en/meeting-agenda.md)

### Filings and risk

- [Which companies disclosed signs of a contest for control this week?](../features/en/control-contest.md)
- [Which companies reported a production shutdown in the past month?](../features/en/risk-events.md)

<details>
<summary>Sample answer · Wemade share transfer</summary>

At the time of the filing, Park Kwan-ho held **39.33%** and Neopulse held **0.92%**. If the agreement closes as disclosed, their stakes will be **0%** and **40.25%**, respectively. Select a shareholder to highlight their stake in both donuts. [Original filing](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260630900888)

</details>

---

<a name="opm-tools"></a>

<details>
<summary>Which tools are available?</summary>

33 tools in total

| Group | Tools | Role |
|---|---|---|
| 🏢 Find a company | [`company`](../../wiki/tools/company.md) | Company identification and recent filings — the entry point for every analysis |
| 🔔 Filing scan & review | [`screener`](../../wiki/tools/screener.md), [`governance_screen`](../../wiki/tools/governance_screen.md) | Market-wide filing digest and sector flows · governance review order for named companies (pilot) |
| 🗳️ AGM & proxy voting | [`proxy_advice_portfolio`](../../wiki/tools/proxy_advice_portfolio.md), [`shareholder_meeting_notice`](../../wiki/tools/shareholder_meeting_notice.md), [`shareholder_meeting_results`](../../wiki/tools/shareholder_meeting_results.md), [`proxy_guideline`](../../wiki/tools/proxy_guideline.md) | Notice (before) and results (after) · policy source text |
| 💰 Ownership, financials, governance | [`ownership_structure`](../../wiki/tools/ownership_structure.md), [`financial_metrics`](../../wiki/tools/financial_metrics.md), [`provisional_earnings`](../../wiki/tools/provisional_earnings.md), [`business_details`](../../wiki/tools/business_details.md), [`asset_holdings`](../../wiki/tools/asset_holdings.md), [`price_multiple_data`](../../wiki/tools/price_multiple_data.md), [`forward_estimates_data`](../../wiki/tools/forward_estimates_data.md), [`trading_data`](../../wiki/tools/trading_data.md), [`performance_analysis`](../../wiki/tools/performance_analysis.md), [`corp_gov_report`](../../wiki/tools/corp_gov_report.md), [`director_board`](../../wiki/tools/director_board.md) | Ownership · actual/provisional results · business description · asset plays · PER/PBR · consensus and revisions · prices, indices, rates · returns, risk, contribution · governance report · board |
| 🎁 Shareholder returns & capital | [`dividend_disclosure`](../../wiki/tools/dividend_disclosure.md), [`dividend_data`](../../wiki/tools/dividend_data.md), [`treasury_share`](../../wiki/tools/treasury_share.md), [`value_up`](../../wiki/tools/value_up.md), [`shareholder_commitment`](../../wiki/tools/shareholder_commitment.md), [`corporate_restructuring`](../../wiki/tools/corporate_restructuring.md), [`dilutive_issuance`](../../wiki/tools/dilutive_issuance.md) | Dividend filings and history · treasury shares · value-up · promises vs execution · mergers/splits · rights issues, CB/BW, capital reduction |
| ⚔️ Contests, deals, risk | [`proxy_contest`](../../wiki/tools/proxy_contest.md), [`corporate_deals`](../../wiki/tools/corporate_deals.md), [`order_contracts`](../../wiki/tools/order_contracts.md), [`risk_events`](../../wiki/tools/risk_events.md), [`financial_notes`](../../wiki/tools/financial_notes.md), [`director_news`](../../wiki/tools/director_news.md) | Control-contest signals · stake deals · orders and supply contracts · [risk events](../features/en/risk-events.md) · financial-company notes · director-candidate news |
| 🔗 Evidence & reference | [`evidence`](../../wiki/tools/evidence.md), [`law_lookup`](../../wiki/tools/law_lookup.md) | Receipt number → original filing URL · two-way charter ↔ law lookup (0 DART API calls) |

</details>

### Copyright and license

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](../../LICENSE)

Commercial use requires a separate license. [Contact](mailto:gunhoqw20@gmail.com)
