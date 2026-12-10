<h1 align="center">OpenProxy MCP</h1>

<p align="center">在 ChatGPT 或 Claude 中查询韩国上市公司的业绩、持股情况和股东大会议案，并查看回答所依据的公告原文。</p>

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

美国公司的季度业绩可以用图表或表格查看，追问某个数字即可打开其对应的 SEC 公告。

<details>
<summary>提问示例</summary>

- [SK 海力士过去三年的营业利润有何变化？](../features/en/financials.md)
- [三星电子现在的市盈率跟过去三年相比算高吗？](../features/en/price_multiple_data.md)
- [过去一年三星电子和 SK 海力士谁涨得更多？跟同期 KOSPI 指数比呢？](../../wiki/tools/performance_analysis.md)

- [英伟达的季度营收和营业利润有什么变化？](../../wiki/tools/us_market.md)
- [英伟达管理层如何解释业绩变化？黄仁勋披露的持股比例有何变化？](../../wiki/tools/us_filings.md)
- [Alphabet 的 A、B、C 类股票在分红和回购上有什么区别？](../../wiki/tools/us_filings.md)
- [从苹果财报的收入附注中查看 iPhone 和服务收入。](../../wiki/tools/us_filings.md)
- [这个营业利润来自公司发布的哪份材料？](../../wiki/tools/us_filings.md)

</details>

### 4. 查看股权结构和股东回报

分别查看第一大股东单独持有的股份及其与关联方的合计持股。按现金分红、股份回购和实际注销分别查看股东回报。

<details>
<summary>提问示例</summary>

- [持有一股三星电子普通股，2025 财年一共能分到多少股息？](../features/en/shareholder-return.md)
- [现代汽车去年回购了多少股，又实际注销了多少股？](../features/en/shareholder-return.md)

</details>

<a name="在同一张表里比较多家公司的投票建议"></a>

### 5. 比较多家公司的股东大会议案和投票建议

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

### 6. 在全市场查找值得关注的公告

按时间范围查找供货合同、股份注销或停产公告。打开原文即可核对合同金额或注销股数。

<details>
<summary>提问示例</summary>

- [本周有哪些公司披露了供货合同？公告中的合同金额分别是多少？](../../wiki/tools/screener.md)
- [本月有哪些公司发布了注销库存股的公告？](../../wiki/tools/screener.md)

</details>

---

<a name="opm-tools"></a>

## 工具索引

工具结构（46 项工具）

| 分类 | 工具 | 作用 |
|---|---|---|
| 🏢 查找公司 | [`company`](../../wiki/tools/company.md) | 识别公司并列出最近公告 —— 所有分析的起点 |
| 🔔 公告扫描与审查 | [`us_filings`](../../wiki/tools/us_filings.md), [`screener`](../../wiki/tools/screener.md), [`governance_screen`](../../wiki/tools/governance_screen.md) | 全市场公告摘要与行业动向 · 指定公司的治理审查顺序（试点） |
| 🗳️ 股东大会与代理投票 | [`proxy_advice_portfolio`](../../wiki/tools/proxy_advice_portfolio.md), [`shareholder_meeting_notice`](../../wiki/tools/shareholder_meeting_notice.md), [`shareholder_meeting_results`](../../wiki/tools/shareholder_meeting_results.md), [`proxy_guideline`](../../wiki/tools/proxy_guideline.md) | 会议通知（会前）与结果（会后）· 政策原文 |
| 💰 股权、财务与治理 | [`ownership_structure`](../../wiki/tools/ownership_structure.md), [`financial_metrics`](../../wiki/tools/financial_metrics.md), [`quarterly_earnings`](../../wiki/tools/quarterly_earnings.md), [`us_market`](../../wiki/tools/us_market.md), [`company_money_flows`](../../wiki/tools/company_money_flows.md), [`supply_chain`](../../wiki/tools/supply_chain.md), [`provisional_earnings`](../../wiki/tools/provisional_earnings.md), [`business_details`](../../wiki/tools/business_details.md), [`asset_holdings`](../../wiki/tools/asset_holdings.md), [`price_multiple_data`](../../wiki/tools/price_multiple_data.md), [`forward_estimates_data`](../../wiki/tools/forward_estimates_data.md), [`trading_data`](../../wiki/tools/trading_data.md), [`performance_analysis`](../../wiki/tools/performance_analysis.md), [`display_chart`](../../wiki/tools/display_chart.md), [`compare_stock_returns`](../../wiki/tools/compare_stock_returns.md), [`meeting_agenda`](../../wiki/tools/meeting_agenda.md), [`screen_low_pbr`](../../wiki/tools/screen_low_pbr.md), [`screen_audit_reelections`](../../wiki/tools/screen_audit_reelections.md), [`screen_shareholder_risk`](../../wiki/tools/screen_shareholder_risk.md), [`corp_gov_report`](../../wiki/tools/corp_gov_report.md), [`director_board`](../../wiki/tools/director_board.md) | 股权结构 · 已确认/初步业绩 · 业务内容 · 资产股 · PER/PBR · 一致预期与修正 · 行情、指数、利率 · 收益率、风险、贡献 · 公司治理报告 · 董事会 |
| 🎁 股东回报与资本 | [`dividend_disclosure`](../../wiki/tools/dividend_disclosure.md), [`dividend_data`](../../wiki/tools/dividend_data.md), [`treasury_share`](../../wiki/tools/treasury_share.md), [`value_up`](../../wiki/tools/value_up.md), [`display_value_up`](../../wiki/tools/display_value_up.md), [`shareholder_commitment`](../../wiki/tools/shareholder_commitment.md), [`corporate_restructuring`](../../wiki/tools/corporate_restructuring.md), [`dilutive_issuance`](../../wiki/tools/dilutive_issuance.md) | 分红公告与历史 · 库存股 · 价值提升 · 承诺与执行 · 合并/分拆 · 增资、可转债/附认股权证债券、减资 |
| ⚔️ 争夺、交易与风险 | [`proxy_contest`](../../wiki/tools/proxy_contest.md), [`corporate_deals`](../../wiki/tools/corporate_deals.md), [`order_contracts`](../../wiki/tools/order_contracts.md), [`risk_events`](../../wiki/tools/risk_events.md), [`financial_notes`](../../wiki/tools/financial_notes.md), [`ir_materials`](../../wiki/tools/ir_materials.md), [`director_news`](../../wiki/tools/director_news.md) | 控制权争夺信号 · 股权收购/出售 · 订单与供货合同 · [风险事件](../features/en/risk-events.md) · 金融公司附注 · 董事候选人新闻 |
| 🔗 依据与参考 | [`evidence`](../../wiki/tools/evidence.md), [`law_lookup`](../../wiki/tools/law_lookup.md) | 接收编号 → 原文地址 · 章程 ↔ 法律双向查询（DART API 0 次） |

### 已有连接和独立安装

聊天应用中已保存的 OpenProxy 地址和 OpenDART 密钥可继续使用。独立安装的用户可以查看[最后公开的服务器源码](https://github.com/MarcoYou/open-proxy-mcp/tree/8e71f134a5dab18fefed8de2fad7613d9b7516a0)。[Glama 原有的源码条目](https://glama.ai/mcp/servers/MarcoYou/open-proxy-mcp)也指向公开发行的源码。当前线上工具通过上方的远程 MCP 地址提供。

### 版权与许可证

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](../../LICENSE)

商业使用需另行签订许可协议。[联系](mailto:gunhoqw20@gmail.com)
