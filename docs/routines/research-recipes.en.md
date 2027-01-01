# Questions to copy and schedule

[한국어](research-recipes.md) · [中文](research-recipes.zh-CN.md)

[Connect OpenProxy MCP](../readme/README.en.md#opm-start), then paste a question below into your chat. Change the period or the companies as you need.

## Ask now

**Results and notes of a Korean company**

> Compare 2025 revenue and operating profit for Samsung Electronics’ DX and DS divisions. Say whether the figures are consolidated and which unit they use, and include the original table from the annual report. If there are transactions between divisions or other adjustments, show them separately.

**A supply chain in US filings**

> Find the Korean companies that NVIDIA’s FY2026 annual report names as memory suppliers. Include the filing date and the original text, and say whether that document confirms volumes or contract amounts. If it names wafer foundries, list them separately from memory.

**An earnings release against the later 10-Q**

> For NVIDIA’s quarter ended October 25, 2026, check whether GAAP revenue and operating income are the same in the earnings release and in the 10-Q filed later. Show the quarter-end date, the date each document came out and the source text for each figure.

## Ask on a schedule

**Morning filing briefing**

> Pick up to five important order filings received between the previous trading day and today. For each, give the company, the counterparty, the contract amount, the filing date and the original. Tell me whether there were no filings or whether part of the search failed.

[OpenDART’s filing search](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001) gives the filing date, not the time. Show a time only when another source confirms it.

Run the question once by hand and check the result. If your app can call OpenProxy MCP from a scheduled task, set it for weekday mornings. See also the [briefing examples for orders, EGMs and AGMs](screener-morning-digest.md) (in Korean).

**New filings for your watchlist**

> Check for new filings from [company name or stock code]. Show only the receipt numbers that are new since the last successful check, with the type, filing date and a link to the original. Compare a correction with the earlier filing. If part of the search fails, list the companies that were missed.

This checks at set times. It does not alert you the moment a filing appears. To avoid repeats, the app that runs the schedule must pass the receipt numbers from the last successful check to the next run. Apps differ in whether a scheduled task can use connected tools, remember earlier runs or stay silent when nothing is new. Try it once before you schedule it. If your app has no scheduling, ask the same question in the chat.

[Weekly comparison of shareholder activism](../../wiki/tools/screen_shareholder_risk.md) (in Korean) · [How to read the data](../ARCHITECTURE.en.md)
