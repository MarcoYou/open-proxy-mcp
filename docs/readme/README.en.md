# OpenProxy MCP

## Business and earnings

- [Which Hanwha Solutions business generates the most revenue?](../features/en/business-details.md)
- [How has Samsung Electronics’ operating profit changed over the past three years?](../features/en/financials.md)

## Valuation and returns

- [Is NAVER’s P/E high compared with its own history?](../features/en/price_multiple_data.md)
- [How did Samsung Electronics perform against KOSPI over the past year?](../../wiki/tools/performance_analysis.md)

## Ownership and shareholder returns

- [How will Wemade’s ownership change under its share transfer agreement?](../features/en/ownership.md)
- [How much did Hyundai Motor return to shareholders through dividends and share cancellations last year?](../features/en/shareholder-return.md)

<a name="compare-voting-recommendations-across-companies"></a>

## Meetings and voting

- [Which items at the Cammsys and Dentium extraordinary meetings warrant an AGAINST vote?](../features/en/proxy-voting.md)
- [What changed in the Cammsys charter, and which clauses were voted on together?](../features/en/meeting-agenda.md)

## Filings and risk

- [Which companies disclosed signs of a contest for control this week?](../features/en/control-contest.md)
- [Which companies reported a production shutdown in the past month?](../features/en/risk-events.md)

## Getting started

<a name="-quick-start"></a>

<details>
<summary>How do I connect OpenProxy to my chat?</summary>

Get a free API key from [OpenDART](https://opendart.fss.or.kr/). In your AI app’s connector settings, name the connector `open-proxy-mcp` and enter the URL below with your key in place of `YOUR_DART_KEY`. Keep the URL containing your key in the connector settings.

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

In a new chat, ask “Show me Samsung Electronics’ three most recent filings” to check the connection.

[Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) · [ChatGPT](https://developers.openai.com/api/docs/guides/developer-mode) · [Perplexity](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors.html)

</details>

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

[![Release](https://img.shields.io/badge/release-v3.0.0-blue.svg)](../RELEASE_NOTES_ENG.md)

</details>

[User guide PDF](../manual/OpenProxy_User_Guide.pdf) · [한국어](../../README.md) · [简体中文](README.zh-CN.md)
