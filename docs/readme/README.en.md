<h1 align="center">OpenProxy MCP</h1>

<p align="center">Ask ChatGPT or Claude about the earnings, ownership and filings of Korean and US listed companies, and check the source behind the answer.<br>For Korean companies, you can also review shareholder meeting agendas and proxy voting.</p>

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

[![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-green.svg)](https://modelcontextprotocol.io/)
[![Tools](https://img.shields.io/badge/tools-catalog-orange.svg)](#opm-tools)
[![Service guide](https://img.shields.io/badge/service-guide-blue.svg)](../RELEASE_NOTES_ENG.md)
[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

[한국어](../../README.md) · [简体中文](README.zh-CN.md)

[Quick Start](#opm-start) · [What can I do with OpenProxy?](#opm-capabilities) · [Tool index](#opm-tools) · [User guide PDF](../manual/OpenProxy_User_Guide.pdf)

</div>

<a name="opm-start"></a>

## 🚀 Quick Start

If your chat app already has `open-proxy-mcp`, start at **step 3**.

### 1. Get an OpenDART key

[Apply for a free OpenDART key](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do). If you already have one, copy it from **인증키 신청/관리 → 인증키 관리** (API key management) on OpenDART.

### 2. Connect your chat app

Copy the address below and replace `YOUR_DART_KEY` with your key. Paste the completed address into the app’s **Server URL** field. Enter `open-proxy-mcp` for the name and choose **None** for authentication.

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

#### <img src="images/chatgpt-icon.png" alt="" width="20" height="20"> [ChatGPT](https://chatgpt.com/plugins)

1. Choose **+ → Add custom MCP server** and enter the name and server URL. Select **No authentication**, review the notice, then choose **Create as a plugin** and install it.
2. Once installed, ask your question normally. ChatGPT may answer using web search. To use OPM’s filing analysis, type `@` and select **open-proxy-mcp**.

#### <img src="images/claude-icon.png" alt="" width="20" height="20"> [Claude](https://claude.ai/plugins)

1. Choose **Add → Add custom connector** and enter the name and server URL. Select **Continue**, then add it with **No sign in**.
2. In a new chat, open **+ → Plugins** and turn on **open-proxy-mcp**.

### 3. Ask your first question

Try asking this in the chat.

> What is Samsung Electronics’ revenue by business segment?

US companies work the same way.

> How have NVIDIA’s quarterly revenue and operating income changed?

<a name="opm-questions"></a>
<a name="opm-capabilities"></a>

## What can I do with OpenProxy?

### 1. Read segment notes and sales breakdowns

For companies with several businesses, the segment notes show revenue and operating profit by division. The business section of the annual report breaks down sales by product or by exports and domestic sales. [Guide to sales breakdowns](../features/en/business-details.md)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/samsung-segment-chat.jpg">
  <img src="images/samsung-segment-chat-full.webp" alt="Claude chat in Korean comparing 2025 revenue and operating profit for Samsung Electronics’ DX and DS divisions">
</picture>

[Samsung Electronics annual report](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820)

<details>
<summary>Example questions</summary>

- [What were HD Hyundai Electric’s 2025 sales by product?](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260316000940)
- [What were 2025 revenue and operating profit in Samsung Electronics’ DX and DS divisions?](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820)
- [What share of Jusung Engineering’s 2025 sales came from exports?](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260318000323)

Jusung Engineering reported KRW 200,856 million in exports on consolidated sales of KRW 310,693 million in 2025, an export share of **64.6%**.

</details>

### 2. Read filings that have no dedicated API

When OpenDART has no field-level endpoint, OpenProxy reads the text and tables of supported filings. A share transfer agreement shows ownership before and after the proposed transaction. A charter amendment shows the old and new wording and which clauses share a vote.

<details>
<summary>Example questions</summary>

- [Who would become Wemade’s largest shareholder if the share transfer closes, and how would their stake change?](../features/en/ownership.md)
- [How large was HD Korea Shipbuilding & Offshore Engineering’s order backlog at the end of last year?](../features/en/business-details.md)

> At the time of the filing, Park Kwan-ho held **39.33%** and Neopulse held **0.92%**. If the agreement closes as disclosed, their stakes will be **0%** and **40.25%**, respectively. Select a shareholder to highlight their stake in both donuts. [Original filing](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260630900888)

</details>

### 3. Compare earnings, valuations and returns

Distinguish reported earnings from preliminary figures and analyst estimates. Track operating profit, compare a stock’s return with the KOSPI over the same period, or check its P/E against its own history.

Ask about several companies at once to see them on one screen. Select a company in the list to open its chart.

<details>
<summary>Example questions</summary>

- [How has SK hynix’s operating profit changed over the past three years?](../features/en/financials.md)
- [Compare quarterly results for Samsung Electronics, SK hynix and Hanmi Semiconductor.](../../wiki/tools/quarterly_earnings.md)
- [Is Samsung Electronics’ current P/E high compared with the past three years?](../features/en/price_multiple_data.md)
- [Which gained more over the past year, Samsung Electronics or SK hynix? How did each compare with the KOSPI?](../../wiki/tools/compare_stock_returns.md)

</details>

### 4. Follow US companies and their SEC filings

See quarterly results and stock prices in charts and tables. Ask where a figure came from to open the filing, or read just the management discussion or the note you need. Insider trades, large stakes and institutional holdings are laid out in tables.

If you don’t know which company to look for, search filings from all companies by form type or by words in the text.

<details>
<summary>Example questions</summary>

- [What drove earnings according to NVIDIA’s management, and how did Jensen Huang’s disclosed stake change?](../../wiki/tools/us_filings.md)
- [Show iPhone and Services sales in Apple’s revenue note.](../../wiki/tools/us_filings.md)
- [Show the management discussion in Wells Fargo’s annual report.](../../wiki/tools/us_filings.md)
- [What are TSMC’s latest filings about?](../../wiki/tools/us_filings.md)
- [How do dividends and buybacks differ across Alphabet’s share classes?](../../wiki/tools/us_filings.md)
- [Find 8-K filings that mention SK hynix.](../../wiki/tools/us_filings.md)
- [Which companies filed an S-1 this week?](../../wiki/tools/us_filings.md)

</details>

### 5. Track ownership and shareholder payouts

See the largest shareholder’s own stake and the total including related parties. Compare cash dividends, share buybacks and the shares the company actually cancelled.

<details>
<summary>Example questions</summary>

- [How much in dividends did one Samsung Electronics common share earn for the 2025 fiscal year?](../features/en/shareholder-return.md)
- [How many shares did Hyundai Motor buy back last year, and how many did it cancel?](../features/en/shareholder-return.md)

</details>

### 6. Open original investor presentations and value-up plans

Find a company’s earnings presentation or corporate value-up plan, open the original PDF and read the pages that answer your question. If a company has not published the material or it cannot be found, OpenProxy says so.

<details>
<summary>Example questions</summary>

- [Get Hanmi Pharmaceutical’s Q3 2026 investor presentation.](../../wiki/tools/ir_materials.md)
- [Show Samsung Securities’ corporate value-up plan.](../../wiki/tools/value_up.md)

</details>

<a name="compare-voting-recommendations-across-companies"></a>

### 7. Compare proxy voting recommendations across companies

Choose annual or extraordinary meetings and a voting approach to get a draft recommendation for each item. Filter for companies with an AGAINST recommendation and select the red count to read the items and reasoning. Export company totals and item-level recommendations to Excel.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/korea-zinc-agm-chat.jpg">
  <img src="images/korea-zinc-agm-chat-full.webp" alt="Claude chat in Korean showing key proposals and voting outcomes at Korea Zinc’s 2026 AGM">
</picture>

[Korea Zinc AGM results](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260325800010)

<details>
<summary>Example questions</summary>

- [What was on the agenda at Samsung Electronics’ AGM this year, and how did the votes go?](../features/en/meeting-agenda.md)
- [Which items, if any, warranted an AGAINST recommendation at this year’s Samsung Electronics and SK hynix AGMs, and why?](../features/en/proxy-voting.md)

</details>

### 8. Find filings across the market

Choose a date range to find supply contracts, share cancellations or production shutdowns. Open the filings to check contract values or the number of shares cancelled.

<details>
<summary>Example questions</summary>

- [Which companies announced supply contracts this week, and what contract values did they disclose?](../../wiki/tools/screener.md)
- [Which companies announced share cancellations this month?](../../wiki/tools/screener.md)

</details>

---

<a name="opm-tools"></a>

## Tool index

You don’t need to memorize tool names. Ask your question normally and the AI picks the right tool. The [tool guide](../../wiki/tools/README.md) (in Korean) explains what each one can answer.

| What you want to do | Main tools |
|---|---|
| Find a company and its recent filings | [`company`](../../wiki/tools/company.md), [`screener`](../../wiki/tools/screener.md) |
| Read the original filing | `filing_section`, [`evidence`](../../wiki/tools/evidence.md) |
| See results and business details | [`financial_metrics`](../../wiki/tools/financial_metrics.md), [`quarterly_earnings`](../../wiki/tools/quarterly_earnings.md), [`provisional_earnings`](../../wiki/tools/provisional_earnings.md), [`business_details`](../../wiki/tools/business_details.md) |
| Compare prices and valuations | [`trading_data`](../../wiki/tools/trading_data.md), [`price_multiple_data`](../../wiki/tools/price_multiple_data.md), [`forward_estimates_data`](../../wiki/tools/forward_estimates_data.md), [`compare_stock_returns`](../../wiki/tools/compare_stock_returns.md) |
| Look up US companies | [`us_market`](../../wiki/tools/us_market.md), [`us_filings`](../../wiki/tools/us_filings.md) |
| Check ownership and governance | [`ownership_structure`](../../wiki/tools/ownership_structure.md), [`corp_gov_report`](../../wiki/tools/corp_gov_report.md), [`director_board`](../../wiki/tools/director_board.md) |
| Check dividends and treasury shares | [`dividend_disclosure`](../../wiki/tools/dividend_disclosure.md), [`treasury_share`](../../wiki/tools/treasury_share.md), [`shareholder_commitment`](../../wiki/tools/shareholder_commitment.md) |
| Open IR and value-up materials | [`ir_materials`](../../wiki/tools/ir_materials.md), [`value_up`](../../wiki/tools/value_up.md) |
| Review meeting agendas and voting | [`meeting_agenda`](../../wiki/tools/meeting_agenda.md), [`shareholder_meeting_results`](../../wiki/tools/shareholder_meeting_results.md), [`proxy_advice_portfolio`](../../wiki/tools/proxy_advice_portfolio.md) |
| Look into contracts, share issuance, disputes and risks | [`order_contracts`](../../wiki/tools/order_contracts.md), [`dilutive_issuance`](../../wiki/tools/dilutive_issuance.md), [`corporate_deals`](../../wiki/tools/corporate_deals.md), [`proxy_contest`](../../wiki/tools/proxy_contest.md), [`risk_events`](../../wiki/tools/risk_events.md) |

### Existing connections and installations

Your saved OpenProxy endpoint and OpenDART key continue to work. For an independently installed copy, see the [last public server source](https://github.com/MarcoYou/open-proxy-mcp/tree/8e71f134a5dab18fefed8de2fad7613d9b7516a0). The [existing Glama source listing](https://glama.ai/mcp/servers/MarcoYou/open-proxy-mcp) also refers to the public source distribution. The remote MCP endpoint above serves the current production tools.

### Copyright and license

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](../../LICENSE)

Commercial use requires a separate license. [Contact](mailto:gunhoqw20@gmail.com)
