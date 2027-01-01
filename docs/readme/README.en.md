<h1 align="center">OpenProxy MCP</h1>

<p align="center">Ask ChatGPT or Claude about the earnings, ownership and filings of Korean and US listed companies, and check the source behind the answer.<br>For Korean companies, you can also review shareholder meeting agendas and proxy voting.</p>

<p align="center">
<a href="#opm-start"><picture>
  <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="images/opm-analysis-banner-dark-en.png">
  <source media="(prefers-color-scheme: dark)" srcset="images/opm-analysis-banner-dark-en-motion.svg">
  <source media="(prefers-reduced-motion: reduce)" srcset="images/opm-analysis-banner-light-en.png">
  <img alt="AI turns source filings into financial analysis and proxy voting analysis." src="images/opm-analysis-banner-light-en-motion.svg">
</picture></a>
</p>

<div align="center">

**[Get started](#opm-start) · [Example questions](#opm-capabilities) · [User guide PDF](../manual/OpenProxy_User_Guide.pdf)**

[한국어](../../README.md) · [简体中文](README.zh-CN.md)

[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

</div>

<a name="opm-start"></a>

## 🚀 Quick Start

There is nothing to install. You add one address to your chat app. If the app already has `open-proxy-mcp`, start at **step 3**.

### 1. Get an OpenDART key

This free key lets OpenProxy look up filings from Korea’s Financial Supervisory Service. [Apply for an OpenDART key](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do). If you already have one, copy it from **인증키 신청/관리 → 인증키 관리** (API key management) on OpenDART.

### 2. Connect your chat app

Copy the address below and replace `YOUR_DART_KEY` with your key. Paste the completed address into the app’s **Server URL** field. Enter `open-proxy-mcp` for the name and choose **None** for authentication.

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

> [!IMPORTANT]
> The completed address contains your personal key. Don’t send it to anyone or post it in public.

#### <img src="images/chatgpt-icon.png" alt="" width="20" height="20"> [ChatGPT](https://chatgpt.com/plugins)

Add it in a web browser, not in the mobile app.

1. Choose **+ → Add custom MCP server** and enter the name and server URL. Select **No authentication**, review the notice, then choose **Create as a plugin** and install it.
2. In the chat box, type `@` and select **open-proxy-mcp** before you ask. Otherwise ChatGPT may answer using web search.

#### <img src="images/claude-icon.png" alt="" width="20" height="20"> [Claude](https://claude.ai/customize/connectors)

The Free plan allows one custom connector.

1. Choose **Add → Add custom connector** and enter the name and server URL. Select **Continue**, then add it with **No sign in**.
2. In a new chat, click `+` and turn on **open-proxy-mcp** under **Connectors** or **Plugins**.

### 3. Ask your first question

Try asking this in the chat.

> What is Samsung Electronics’ revenue by business segment?

US companies work the same way.

> How have NVIDIA’s quarterly revenue and operating income changed?

You are connected if the answer shows that `open-proxy-mcp` was used and links to the filings.

<details>
<summary>No answer, or an answer from web search?</summary>

- Check that **open-proxy-mcp** is turned on in the chat box.
- Check that the address has no spaces or line breaks and that you copied the whole key.
- If it still doesn’t work, open an [issue](https://github.com/MarcoYou/open-proxy-mcp/issues) with your question and the time you asked it. Leave out your key and the completed address.

</details>

<a name="opm-questions"></a>
<a name="opm-capabilities"></a>

## What you can ask

### Compare earnings and stock prices

- Compare quarterly results for Samsung Electronics, SK hynix and Hanmi Semiconductor.
- How much has the 2026 operating profit estimate for SK hynix changed over the past three months?
- Is Samsung Electronics’ current P/E high compared with the past three years?
- Which gained more over the past year, Samsung Electronics or SK hynix? How did each compare with the KOSPI?

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="images/earnings-compare-ko-phone-dark.png">
  <source media="(max-width: 600px)" srcset="images/earnings-compare-ko-phone.png">
  <source media="(prefers-color-scheme: dark)" srcset="images/earnings-compare-ko-dark.png">
  <img src="images/earnings-compare-ko.png" alt="Screen in Korean comparing Q3 2026 revenue, operating profit and margin for Samsung Electronics, SK hynix and Hanmi Semiconductor, with SK hynix’s quarterly chart open" width="780">
</picture>

Select a company in the list to open its chart. Reported results, preliminary figures and analyst estimates are kept apart. Chart labels are in Korean. [Guide to earnings](../features/en/financials.md) · [Guide to valuation](../features/en/price_multiple_data.md)

### See sales by division and product

- What were 2025 revenue and operating profit in Samsung Electronics’ DX and DS divisions?
- What were HD Hyundai Electric’s 2025 sales by product?
- What share of Jusung Engineering’s 2025 sales came from exports?

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/samsung-segment-chat.jpg">
  <img src="images/samsung-segment-chat-full.webp" alt="Claude chat in Korean comparing 2025 revenue and operating profit for Samsung Electronics’ DX and DS divisions">
</picture>

OpenProxy reads the segment notes in the financial statements and the sales tables in the annual report. [Samsung Electronics annual report](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820) · [Guide to sales breakdowns](../features/en/business-details.md)

### Follow US companies and their SEC filings

- How did NVIDIA’s management explain the change in results?
- Show iPhone and Services sales in Apple’s revenue note.
- What are TSMC’s latest filings about?
- Find 8-K filings that mention SK hynix.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="images/us-earnings-ko-phone-dark.png">
  <source media="(max-width: 600px)" srcset="images/us-earnings-ko-phone.png">
  <source media="(prefers-color-scheme: dark)" srcset="images/us-earnings-ko-dark.png">
  <img src="images/us-earnings-ko.png" alt="Chart in Korean of NVIDIA’s quarterly revenue and operating income. For the quarter ended October 2026, revenue was $115.8 billion and operating income was $77.5 billion" width="780">
</picture>

Ask where a figure came from to open that quarter’s filing. Insider trades, large stakes and institutional holdings are laid out in tables.

### Find filings across the market

- Which companies announced contracts worth more than 30% of their sales in December 2026?
- Which companies announced supply contracts in the past week, and what were the contract values?
- Which companies announced share cancellations in the past month?

> **Example answer** (looked up on January 1, 2027) · In December 2026, 32 new contracts were worth more than 30% of the company’s sales. They include GigaVis at KRW 54.0 billion (103% of sales), S-Oil at KRW 28.5 trillion (83%) and Samsung E&A at KRW 3.6 trillion (40%). Each contract links to the original filing.

### Check backlog and contracts

- How large was HD Korea Shipbuilding & Offshore Engineering’s order backlog at the end of September 2026?
- Show the supply contracts Yuhan signed in 2026 and how long each one runs.

> **Example answer** · HD Korea Shipbuilding & Offshore Engineering had a consolidated backlog of KRW 85.51 trillion at the end of September 2026: KRW 72.36 trillion in shipbuilding, KRW 1.37 trillion in offshore plants and KRW 11.78 trillion in other businesses. [Quarterly report](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000939)

When OpenDART has no field for an item, OpenProxy reads the text and tables of the filing.

### Track ownership, dividends and buybacks

- Who would become Wemade’s largest shareholder if the share transfer closes, and how would their stake change?
- How much in dividends did one Samsung Electronics common share earn for the 2025 fiscal year?
- How many shares did Hyundai Motor buy back in 2026, and how many did it decide to cancel?

The largest shareholder’s own stake is shown apart from the total that includes related parties. Buybacks separate the board’s decision from what was carried out. [Guide to ownership](../features/en/ownership.md) · [Guide to shareholder payouts](../features/en/shareholder-return.md)

### Open original investor presentations and value-up plans

- Get SK hynix’s Q3 2026 investor presentation.
- Show Samsung Securities’ corporate value-up plan.

OpenProxy opens the original PDF and reads the pages that answer your question. If a company has not published the material or it cannot be found, it says so.

<a name="compare-voting-recommendations-across-companies"></a>

### Review shareholder meetings and proxy voting

- What was on the agenda at Samsung Electronics’ 2026 AGM, and how did the votes go?
- Which items, if any, warranted an AGAINST recommendation at the 2026 Samsung Electronics and SK hynix AGMs, and why?

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/korea-zinc-agm-chat.jpg">
  <img src="images/korea-zinc-agm-chat-full.webp" alt="Scene in Korean: a question about Korea Zinc’s 2026 AGM opens the voting results in the chat, and each proposal shows its votes and the reason. Electing five directors passed with 62.9%, electing six was rejected with 52.2%">
</picture>

Compare FOR, AGAINST and REVIEW recommendations in one table and export them to Excel. For charter amendments, the old and new wording of each clause appear side by side. Recommendations are drafts that no person has reviewed, and OpenProxy never casts a vote for you. [Korea Zinc AGM results](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260325800010) · [Guide to proxy voting analysis](../features/en/proxy-voting.md)

<a name="opm-tools"></a>

## Learn more

- [User guide PDF](../manual/OpenProxy_User_Guide.pdf): worked examples and questions to try
- [Questions to copy and schedule](../routines/research-recipes.md) (in Korean): a morning filing briefing, new filings for your watchlist and more
- [Data and sources](../ARCHITECTURE.md) (in Korean): where the data comes from and how to read it
- [Tool guide](../../wiki/tools/README.md) (in Korean): what each tool can answer. You don’t need to memorize tool names. Ask your question normally and the AI picks the right one.

### Existing connections and installations

Your saved OpenProxy endpoint and OpenDART key continue to work. For an independently installed copy, see the [last public server source](https://github.com/MarcoYou/open-proxy-mcp/tree/8e71f134a5dab18fefed8de2fad7613d9b7516a0). The [existing Glama source listing](https://glama.ai/mcp/servers/MarcoYou/open-proxy-mcp) also refers to the public source distribution. The remote MCP endpoint above serves the current production tools.

### Copyright and license

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](../../LICENSE)

Commercial use requires a separate license. [Contact](mailto:gunhoqw20@gmail.com)
