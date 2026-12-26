<h1 align="center">OpenProxy MCP</h1>

<p align="center">在 ChatGPT 或 Claude 中查询韩国和美国上市公司的业绩、持股情况和公告，并查看回答所依据的原文。<br>韩国上市公司还可以查看股东大会议案和投票分析。</p>

<p align="center">
<a href="images/opm-analysis-banner-light-zh-CN-motion.svg#gh-light-mode-only"><picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/opm-analysis-banner-light-zh-CN.png">
  <img alt="AI 汇集公告原文，生成财务分析和投票分析。" src="images/opm-analysis-banner-light-zh-CN-motion.svg">
</picture></a>
<a href="images/opm-analysis-banner-dark-zh-CN-motion.svg#gh-dark-mode-only"><picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/opm-analysis-banner-dark-zh-CN.png">
  <img alt="AI 汇集公告原文，生成财务分析和投票分析。" src="images/opm-analysis-banner-dark-zh-CN-motion.svg">
</picture></a>
</p>

<div align="center">

[![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-green.svg)](https://modelcontextprotocol.io/)
[![Tools](https://img.shields.io/badge/tools-catalog-orange.svg)](#opm-tools)
[![Service guide](https://img.shields.io/badge/service-guide-blue.svg)](../RELEASE_NOTES_ENG.md)
[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

[한국어](../../README.md) · [English](README.en.md)

[快速开始](#opm-start) · [OpenProxy 可以做什么？](#opm-capabilities) · [工具索引](#opm-tools) · [英文使用手册 PDF](../manual/OpenProxy_User_Guide.pdf)

</div>

<a name="opm-start"></a>

## 🚀 快速开始

如果聊天应用中已有 `open-proxy-mcp`，可直接从**第 3 步**开始。

### 1. 获取 OpenDART 密钥

[申请免费的 OpenDART 密钥](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do)。如果已有密钥，可以在 OpenDART 的 **인증키 신청/관리 → 인증키 관리**（密钥管理）中复制。

### 2. 连接聊天应用

复制下面的地址，将 `YOUR_DART_KEY` 替换为自己的密钥，然后把完整地址粘贴到应用的**服务器 URL** 栏。名称填 `open-proxy-mcp`，身份验证方式选 **None（无）**。

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

#### <img src="images/chatgpt-icon.png" alt="" width="20" height="20"> [ChatGPT](https://chatgpt.com/plugins)

1. 点击 **+ → Add custom MCP server**，填写名称和服务器 URL。选择 **No authentication**，阅读提示，点击 **Create as a plugin** 并安装。
2. 安装后可以直接提问。ChatGPT 也可能通过网页搜索作答。如需使用 OPM 分析公告，在输入框键入 `@` 并选择 **open-proxy-mcp**。

#### <img src="images/claude-icon.png" alt="" width="20" height="20"> [Claude](https://claude.ai/plugins)

1. 点击 **Add → Add custom connector**，填写名称和服务器 URL。点击 **Continue**，选择 **No sign in** 后完成添加。
2. 在新对话的输入框打开 **+ → Plugins**，启用 **open-proxy-mcp**。

### 3. 提出第一个问题

在聊天框中试着问：

> 三星电子各业务部门的营收是多少？

美国公司也可以这样提问。

> 英伟达的季度营收和营业利润有什么变化？

<a name="opm-questions"></a>
<a name="opm-capabilities"></a>

## OpenProxy 可以做什么？

### 1. 阅读财报附注和销售明细

像三星电子这样业务多元的公司，可以从财务报表附注中比较各业务部门的收入和营业利润。想看各类产品的销售额或出口占比，可以查阅年报“业务内容”中的销售明细表。[销售明细指南（英文）](../features/en/business-details.md)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/samsung-segment-chat.jpg">
  <img src="images/samsung-segment-chat-full.webp" alt="Claude 韩文对话中对比三星电子 DX 和 DS 部门 2025 年营收和营业利润">
</picture>

[三星电子年度报告](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820)

<details>
<summary>提问示例</summary>

- [HD 现代电气 2025 年各类产品的销售额是多少？](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260316000940)
- [三星电子 2025 年 DX 和 DS 两个部门的营收和营业利润分别是多少？](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820)
- [Jusung Engineering 2025 年的出口占销售额多少？](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260318000323)

根据 Jusung Engineering 的合并销售明细表，2025 年出口额为 200,856 百万韩元，总销售额为 310,693 百万韩元，出口占比为 **64.6%**。

</details>

### 2. 读取没有专门查询 API 的公告

对于 OpenDART 未提供独立查询接口的项目，OpenProxy 可从支持的公告正文和表格中提取信息。例如，股份转让协议列出履约前后的持股比例，章程修订案可对照新旧条款，并查看哪些条款合并表决。

<details>
<summary>提问示例</summary>

- [娱美德的股份转让完成后，谁会成为第一大股东？持股比例会怎么变？](../features/en/ownership.md)
- [HD 韩国造船海洋去年年底还有多少在手订单？](../features/en/business-details.md)

> 公告披露时，朴瓘镐（박관호）持股 **39.33%**，Neopulse 持股 **0.92%**。若按公告条款完成交易，两者的持股比例将分别变为 **0%** 和 **40.25%**。点选股东即可在两张环形图中同时突出显示其持股。 [公告原文](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260630900888)

</details>

### 3. 比较业绩、估值和股价回报

区分正式财报、初步业绩和分析师预测，跟踪营业利润变化。还可以将个股收益率与同期 KOSPI 指数对照，或比较当前市盈率与历史水平。

一次询问多家公司时，结果会集中显示在同一个画面中。从列表中选择公司，即可打开该公司的图表。

<details>
<summary>提问示例</summary>

- [SK 海力士过去三年的营业利润有何变化？](../features/en/financials.md)
- [比较三星电子、SK 海力士和韩美半导体的季度业绩。](../../wiki/tools/quarterly_earnings.md)
- [三星电子现在的市盈率跟过去三年相比算高吗？](../features/en/price_multiple_data.md)
- [过去一年三星电子和 SK 海力士谁涨得更多？跟同期 KOSPI 指数比呢？](../../wiki/tools/compare_stock_returns.md)

</details>

### 4. 查看美国公司的业绩和 SEC 公告

季度业绩和股价以图表和表格显示。追问数字的出处，即可打开对应的公告原文。管理层分析和财报附注可以只读需要的部分。内部人交易、大额持股和机构投资者的持仓会整理成表格。

即使不知道是哪家公司，也可以按表格类型或正文中的词语搜索所有公司的公告。

<details>
<summary>提问示例</summary>

- [英伟达管理层如何解释业绩变化？黄仁勋披露的持股比例有何变化？](../../wiki/tools/us_filings.md)
- [从苹果财报的收入附注中查看 iPhone 和服务收入。](../../wiki/tools/us_filings.md)
- [查看富国银行年报中的管理层分析。](../../wiki/tools/us_filings.md)
- [台积电最近提交的公告是什么内容？](../../wiki/tools/us_filings.md)
- [Alphabet 的 A、B、C 类股票在分红和回购上有什么区别？](../../wiki/tools/us_filings.md)
- [查找提到 SK 海力士的 8-K 公告。](../../wiki/tools/us_filings.md)
- [本周有哪些公司提交了 S-1？](../../wiki/tools/us_filings.md)

</details>

### 5. 查看股权结构和股东回报

分别查看第一大股东单独持有的股份及其与关联方的合计持股。按现金分红、股份回购和实际注销分别查看股东回报。

<details>
<summary>提问示例</summary>

- [持有一股三星电子普通股，2025 财年一共能分到多少股息？](../features/en/shareholder-return.md)
- [现代汽车去年回购了多少股，又实际注销了多少股？](../features/en/shareholder-return.md)

</details>

### 6. 打开 IR 资料和企业价值提升计划的原件

查找公司发布的业绩资料和企业价值提升计划，打开 PDF 原件，并阅读与问题相关的页面。如果公司没有公开资料或无法找到，会如实说明。

<details>
<summary>提问示例</summary>

- [提供韩美药品 2026 年第三季度的 IR 资料。](../../wiki/tools/ir_materials.md)
- [查看三星证券的企业价值提升计划。](../../wiki/tools/value_up.md)

</details>

<a name="在同一张表里比较多家公司的投票建议"></a>

### 7. 比较多家公司的股东大会议案和投票建议

指定年度或临时股东大会及判断标准，即可查看逐项投票建议草案。筛选有反对建议的公司，点击红色反对数就能看到具体议案和理由。公司汇总和各项议案的依据可导出为 Excel 文件。

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/korea-zinc-agm-chat.jpg">
  <img src="images/korea-zinc-agm-chat-full.webp" alt="Claude 韩文对话展示高丽锌业 2026 年度股东大会的主要议案和表决结果">
</picture>

[高丽锌业股东大会决议公告](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260325800010)

<details>
<summary>提问示例</summary>

- [三星电子今年的年度股东大会有哪些议案？表决结果如何？](../features/en/meeting-agenda.md)
- [三星电子和 SK 海力士今年的年度股东大会上，有哪些议案值得建议投反对票？为什么？](../features/en/proxy-voting.md)

</details>

### 8. 在全市场查找值得关注的公告

按时间范围查找供货合同、股份注销或停产公告。打开原文即可核对合同金额或注销股数。

<details>
<summary>提问示例</summary>

- [本周有哪些公司披露了供货合同？公告中的合同金额分别是多少？](../../wiki/tools/screener.md)
- [本月有哪些公司发布了注销库存股的公告？](../../wiki/tools/screener.md)

</details>

---

<a name="opm-tools"></a>

## 工具索引

无需记住工具名称。像平常一样提问，AI 会选择合适的工具。各工具能回答的内容请参阅[工具指南（韩文）](../../wiki/tools/README.md)。

| 想做什么 | 主要工具 |
|---|---|
| 查找公司和最近公告 | [`company`](../../wiki/tools/company.md), [`screener`](../../wiki/tools/screener.md) |
| 阅读公告原文 | `filing_section`, [`evidence`](../../wiki/tools/evidence.md) |
| 查看业绩和业务内容 | [`financial_metrics`](../../wiki/tools/financial_metrics.md), [`quarterly_earnings`](../../wiki/tools/quarterly_earnings.md), [`provisional_earnings`](../../wiki/tools/provisional_earnings.md), [`business_details`](../../wiki/tools/business_details.md) |
| 比较股价和估值 | [`trading_data`](../../wiki/tools/trading_data.md), [`price_multiple_data`](../../wiki/tools/price_multiple_data.md), [`forward_estimates_data`](../../wiki/tools/forward_estimates_data.md), [`compare_stock_returns`](../../wiki/tools/compare_stock_returns.md) |
| 查看美国公司 | [`us_market`](../../wiki/tools/us_market.md), [`us_filings`](../../wiki/tools/us_filings.md) |
| 查看持股和公司治理 | [`ownership_structure`](../../wiki/tools/ownership_structure.md), [`corp_gov_report`](../../wiki/tools/corp_gov_report.md), [`director_board`](../../wiki/tools/director_board.md) |
| 查看分红和库存股 | [`dividend_disclosure`](../../wiki/tools/dividend_disclosure.md), [`treasury_share`](../../wiki/tools/treasury_share.md), [`shareholder_commitment`](../../wiki/tools/shareholder_commitment.md) |
| 打开 IR 和价值提升资料 | [`ir_materials`](../../wiki/tools/ir_materials.md), [`value_up`](../../wiki/tools/value_up.md) |
| 审查股东大会议案和投票 | [`meeting_agenda`](../../wiki/tools/meeting_agenda.md), [`shareholder_meeting_results`](../../wiki/tools/shareholder_meeting_results.md), [`proxy_advice_portfolio`](../../wiki/tools/proxy_advice_portfolio.md) |
| 了解合同、增资、纠纷和风险 | [`order_contracts`](../../wiki/tools/order_contracts.md), [`dilutive_issuance`](../../wiki/tools/dilutive_issuance.md), [`corporate_deals`](../../wiki/tools/corporate_deals.md), [`proxy_contest`](../../wiki/tools/proxy_contest.md), [`risk_events`](../../wiki/tools/risk_events.md) |

### 已有连接和独立安装

聊天应用中已保存的 OpenProxy 地址和 OpenDART 密钥可继续使用。独立安装的用户可以查看[最后公开的服务器源码](https://github.com/MarcoYou/open-proxy-mcp/tree/8e71f134a5dab18fefed8de2fad7613d9b7516a0)。[Glama 原有的源码条目](https://glama.ai/mcp/servers/MarcoYou/open-proxy-mcp)也指向公开发行的源码。当前线上工具通过上方的远程 MCP 地址提供。

### 版权与许可证

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](../../LICENSE)

商业使用需另行签订许可协议。[联系](mailto:gunhoqw20@gmail.com)
