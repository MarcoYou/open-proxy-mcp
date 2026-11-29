# OpenProxy MCP

OpenProxy lets you explore Korean listed companies through their filings. Connect it to ChatGPT or Claude and ask about a company in your own words. You can compare earnings, follow changes in ownership, or review shareholder meeting items alongside the filings behind the answer.

<a name="-quick-start"></a>

<details>
<summary>Getting started · Connect your AI</summary>

Get a free API key from [OpenDART](https://opendart.fss.or.kr/). In your AI app’s connector settings, name the connector `open-proxy-mcp` and enter the URL below with your key in place of `YOUR_DART_KEY`. Keep the URL containing your key in the connector settings.

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

In a new chat, ask “Show me Samsung Electronics’ three most recent filings” to check the connection.

[Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) · [ChatGPT](https://developers.openai.com/api/docs/guides/developer-mode) · [Perplexity](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors.html)

</details>

## What would you like to find out?

<details>
<summary>Where does this company earn its money, and how are earnings changing?</summary>

> Which of Hanwha Solutions’ businesses brings in the most revenue? Show its operating profit over the last three years, too.

Explore revenue and profit by segment and compare reported results with estimates for future periods.

[Business segments](../features/en/business-details.md) · [Financial results](../features/en/financials.md)

</details>

<details>
<summary>How does the share price compare with its history and the market?</summary>

> Is NAVER’s P/E high for the company? How did its shares perform against KOSPI over the past year?

Examine the price relative to earnings or book value and compare stock and index returns over the same period.

[Valuation measures](../features/en/price_multiple_data.md)

</details>

<details>
<summary>Who owns the shares, and what has the company returned to shareholders?</summary>

> How will Wemade’s ownership change under its share transfer agreement?

Select a shareholder to highlight their stake before the transfer and their expected stake afterward in both donut charts. You can also ask about dividends, buybacks and cancellations.

[Ownership changes](../features/en/ownership.md) · [Shareholder returns](../features/en/shareholder-return.md)

</details>

<a name="compare-voting-recommendations-across-companies"></a>

<details>
<summary>Which items at the shareholder meeting need a closer look?</summary>

> Analyze the extraordinary shareholder meetings of Cammsys and Dentium.

Select a company’s AGAINST count to read the items and reasons. For charter amendments, inspect the old and proposed wording and see which clauses shared a vote.

[Voting comparison and Excel export](../features/en/proxy-voting.md) · [Meeting items and charter amendments](../features/en/meeting-agenda.md)

</details>

<details>
<summary>Which recent filings are worth a closer look?</summary>

> Did any filings this week signal a contest for control?

Find tender offers, proxy solicitations and litigation, then open the filings to check the issuer and date.

[Control contests](../features/en/control-contest.md)

</details>

<details>
<summary>Tool catalog and project information</summary>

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

See the [license](../../LICENSE) for terms, including commercial use, and the [security policy](../../SECURITY.md) to report a concern. Voting recommendations are drafts for a person to review against the filings.

gunhoqw20@gmail.com

</details>

[User guide PDF](../manual/OpenProxy_User_Guide.pdf) · [한국어](../../README.md) · [简体中文](README.zh-CN.md)
