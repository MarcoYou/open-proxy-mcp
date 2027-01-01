# Data and sources

[한국어](ARCHITECTURE.md) · [中文](ARCHITECTURE.zh-CN.md)

OpenProxy MCP lets ChatGPT and Claude look up company filings and market data, so their answers come with evidence.

```text
Question in your chat app → OpenProxy MCP tool → filings and market data
                          ← tables, figures and links to the originals ←
```

The chat app calls the tool that fits your question and summarizes the result. When you quote a filing, ask for the table or paragraph as well. See [how to read a filing from search to original](TOOL_CALLING.en.md) and [what each tool covers](../wiki/tools/README.en.md).

## Each kind of data has its own basis

| Data | How to read it |
| --- | --- |
| Company filings | Check the company, period and unit in the original, such as Korea’s DART and exchange filings or US SEC EDGAR. Keep consolidated and separate figures apart, and single quarters apart from cumulative ones. |
| Market data | Prices and volumes belong to the day they were observed. That day need not match the company’s quarter-end or filing date. |
| Earnings releases and estimates | Preliminary results, figures in periodic reports and forecasts are not the same thing. Check which one you have and when it came out. |

## Example: check the scope even when there is a link

In the [manufacturing section of NVIDIA’s annual report](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm), looking for **Korean memory suppliers** is a different question from looking for **all suppliers worldwide**. A report that names a supplier does not necessarily disclose volumes or contract amounts.

When an answer lacks a figure or a relationship, tell **not found in the data searched** apart from **not disclosed by the company**. Keep the announcement date apart from the filing date of the later periodic report, too. Even if both show the same figure, the later document did not exist yet when the results were announced.

[Questions to copy and schedule](routines/research-recipes.en.md) · [How to connect](readme/README.en.md#opm-start)
