# OpenProxy MCP

<picture>
  <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="images/opm-readme-hero-dark-zh-CN-20261123.png">
  <source media="(prefers-reduced-motion: reduce)" srcset="images/opm-readme-hero-light-zh-CN-20261123.png">
  <source media="(prefers-color-scheme: dark)" srcset="images/opm-readme-hero-dark-zh-CN-20261123.gif">
  <source media="(prefers-color-scheme: light)" srcset="images/opm-readme-hero-light-zh-CN-20261123.gif">
  <img alt="AI 根据公告原文展示财务指标、附注中的分部收入趋势，以及各项议案的投票建议" src="images/opm-readme-hero-light-zh-CN-20261123.png">
</picture>

在 AI 聊天中连接 OpenProxy，即可查阅韩国上市公司的业绩、股权和股东大会议案，并核对公告原文。

## 🚀 快速开始

### 1. 获取免费的 API 密钥

在 [English OpenDART](https://engopendart.fss.or.kr/) 注册并申请认证密钥（免费，立即发放）。

### 2. 连接 AI 服务

在添加连接器或应用时，将以下 URL 填入服务器地址，并命名为 `open-proxy-mcp`。

```
https://open-proxy-mcp.fly.dev/mcp?opendart=您的_DART_API_密钥
```

<details>
<summary>各平台的连接入口</summary>

| 服务  |  设置路径 |
| --- | --- |
| [**Claude**](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)  |  `Customize → Connectors → + → Add custom connector` |
| [**ChatGPT**](https://developers.openai.com/api/docs/guides/developer-mode)  |  `Settings → Security and login → Developer mode`，然后选择 `Plugins → +` |
| [**Perplexity**](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors.html)  |  `Account settings → Connectors → + Custom connector → Remote` |

</details>

> 请只在连接器设置中填写此 URL。OpenProxy 不保存密钥原文，并在日志中隐去密钥。

### 3. 发送第一个问题

在新对话中输入 `显示三星电子的公司信息和最近 3 条公告`。如果出现公司信息和公告列表，说明连接成功。之后无需知道工具名称，直接用自然语言提问即可。

<details>
<summary>在 Claude 中打开提示词与资源</summary>

点击聊天输入框中的 `+`，然后选择 `Connectors → Add from open-proxy-mcp`（[英文界面的菜单位置](images/claude-resource-picker-en-20260907.png)）。

- `Company Snapshot`（公司概览）— 快速浏览公司、业务、业绩、股价与股东信息
- `OpenProxy Feature Guide`（功能指南）— 当前已注册的工具与功能（`tools_guide` resource）
- `Open Proxy Guideline` — 代理投票分析使用的政策原文

</details>

## 业务与业绩

- [韩华解决方案的哪项业务收入最高？](../features/en/business-details.md)
- [三星电子过去三年的营业利润有什么变化？](../features/en/financials.md)

## 估值与回报

- [NAVER 目前的市盈率与自身历史相比算高吗？](../features/en/price_multiple_data.md)
- [过去一年三星电子的收益率与 KOSPI 相比如何？](../../wiki/tools/performance_analysis.md)

## 股权与股东回报

- [Wemade 的股份转让协议履行前后，各股东的持股比例会怎样变化？](../features/en/ownership.md)
- [现代汽车去年通过分红和注销股份向股东回馈了多少？](../features/en/shareholder-return.md)

<a name="在同一张表里比较多家公司的投票建议"></a>

## 股东大会与投票

- [Cammsys 和 Dentium 的临时股东大会上，哪些议案值得投反对票？](../features/en/proxy-voting.md)
- [Cammsys 的章程改了哪些条款？哪些条款合并表决？](../features/en/meeting-agenda.md)

## 公告与风险

- [本周哪些公司的公告出现了控制权争夺的信号？](../features/en/control-contest.md)
- [过去一个月有哪些公司发布了停产公告？](../features/en/risk-events.md)

<details>
<summary>有哪些工具可以使用？</summary>

工具结构（33 项工具）

| 分类 | 工具 | 作用 |
|---|---|---|
| 🏢 查找公司 | [`company`](../../wiki/tools/company.md) | 识别公司并列出最近公告 —— 所有分析的起点 |
| 🔔 公告扫描与审查 | [`screener`](../../wiki/tools/screener.md), [`governance_screen`](../../wiki/tools/governance_screen.md) | 全市场公告摘要与行业动向 · 指定公司的治理审查顺序（试点） |
| 🗳️ 股东大会与代理投票 | [`proxy_advice_portfolio`](../../wiki/tools/proxy_advice_portfolio.md), [`shareholder_meeting_notice`](../../wiki/tools/shareholder_meeting_notice.md), [`shareholder_meeting_results`](../../wiki/tools/shareholder_meeting_results.md), [`proxy_guideline`](../../wiki/tools/proxy_guideline.md) | 会议通知（会前）与结果（会后）· 政策原文 |
| 💰 股权、财务与治理 | [`ownership_structure`](../../wiki/tools/ownership_structure.md), [`financial_metrics`](../../wiki/tools/financial_metrics.md), [`provisional_earnings`](../../wiki/tools/provisional_earnings.md), [`business_details`](../../wiki/tools/business_details.md), [`asset_holdings`](../../wiki/tools/asset_holdings.md), [`price_multiple_data`](../../wiki/tools/price_multiple_data.md), [`forward_estimates_data`](../../wiki/tools/forward_estimates_data.md), [`trading_data`](../../wiki/tools/trading_data.md), [`performance_analysis`](../../wiki/tools/performance_analysis.md), [`corp_gov_report`](../../wiki/tools/corp_gov_report.md), [`director_board`](../../wiki/tools/director_board.md) | 股权结构 · 已确认/初步业绩 · 业务内容 · 资产股 · PER/PBR · 一致预期与修正 · 行情、指数、利率 · 收益率、风险、贡献 · 公司治理报告 · 董事会 |
| 🎁 股东回报与资本 | [`dividend_disclosure`](../../wiki/tools/dividend_disclosure.md), [`dividend_data`](../../wiki/tools/dividend_data.md), [`treasury_share`](../../wiki/tools/treasury_share.md), [`value_up`](../../wiki/tools/value_up.md), [`shareholder_commitment`](../../wiki/tools/shareholder_commitment.md), [`corporate_restructuring`](../../wiki/tools/corporate_restructuring.md), [`dilutive_issuance`](../../wiki/tools/dilutive_issuance.md) | 分红公告与历史 · 库存股 · 价值提升 · 承诺与执行 · 合并/分拆 · 增资、可转债/附认股权证债券、减资 |
| ⚔️ 争夺、交易与风险 | [`proxy_contest`](../../wiki/tools/proxy_contest.md), [`corporate_deals`](../../wiki/tools/corporate_deals.md), [`order_contracts`](../../wiki/tools/order_contracts.md), [`risk_events`](../../wiki/tools/risk_events.md), [`financial_notes`](../../wiki/tools/financial_notes.md), [`director_news`](../../wiki/tools/director_news.md) | 控制权争夺信号 · 股权收购/出售 · 订单与供货合同 · [风险事件](../features/en/risk-events.md) · 金融公司附注 · 董事候选人新闻 |
| 🔗 依据与参考 | [`evidence`](../../wiki/tools/evidence.md), [`law_lookup`](../../wiki/tools/law_lookup.md) | 接收编号 → 原文地址 · 章程 ↔ 法律双向查询（DART API 0 次） |

[![Release](https://img.shields.io/badge/release-v3.0.0-blue.svg)](../RELEASE_NOTES_ENG.md)

</details>

[英文使用手册 PDF](../manual/OpenProxy_User_Guide.pdf) · [한국어](../../README.md) · [English](README.en.md)
