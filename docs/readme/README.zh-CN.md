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

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-green.svg)](https://modelcontextprotocol.io/)
[![Tools](https://img.shields.io/badge/tools-33-orange.svg)](#opm-tools)
[![Release](https://img.shields.io/badge/release-v3.0.0-blue.svg)](../RELEASE_NOTES_ENG.md)
[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

[한국어](../../README.md) · [English](README.en.md)

[快速开始](#opm-start) · [可以这样问](#opm-questions) · [工具索引](#opm-tools) · [英文使用手册 PDF](../manual/OpenProxy_User_Guide.pdf)

</div>

<a name="opm-start"></a>

## 🚀 快速开始

1. 在 [OpenDART](https://opendart.fss.or.kr/) 申请免费 API 密钥。
2. 将下方地址中的 `YOUR_DART_KEY` 替换为你的密钥。连接名称填 `open-proxy-mcp`，认证方式选**无认证**。仅在连接设置中输入含密钥的地址。

   ```text
   https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
   ```

3. 在新聊天中选择已添加的连接，提问：“给我看看三星电子最近的三份公告。”看到公司名称和公告列表即表示连接成功。

<details>
<summary>如何连接聊天应用</summary>

- [ChatGPT](https://developers.openai.com/api/docs/guides/custom-mcp-server) — `Plugins → + → Add custom MCP server`. 创建并安装插件，在新聊天中输入 `@` 选择它。
- [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) — `Customize → Connectors → + Add → Add custom connector`. 添加后，在新聊天的 `+ → Connectors` 中启用。
- [Perplexity](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors) — `Plugins → Add custom → Add MCP connector → Remote`. 传输方式选 Streamable HTTP，然后保存。

</details>

<a name="opm-questions"></a>

## 可以这样问

### 业务与业绩

- [韩华解决方案的哪项业务收入最高？](../features/en/business-details.md)
- [三星电子过去三年的营业利润有什么变化？](../features/en/financials.md)

### 估值与回报

- [NAVER 目前的市盈率与自身历史相比算高吗？](../features/en/price_multiple_data.md)
- [过去一年三星电子的收益率与 KOSPI 相比如何？](../../wiki/tools/performance_analysis.md)

### 股权与股东回报

- [Wemade 的股份转让协议履行前后，各股东的持股比例会怎样变化？](../features/en/ownership.md)
- [现代汽车去年通过分红和注销股份向股东回馈了多少？](../features/en/shareholder-return.md)

<a name="在同一张表里比较多家公司的投票建议"></a>

### 股东大会与投票

- [Cammsys 和 Dentium 的临时股东大会上，哪些议案值得投反对票？](../features/en/proxy-voting.md)
- [Cammsys 的章程改了哪些条款？哪些条款合并表决？](../features/en/meeting-agenda.md)

### 公告与风险

- [本周哪些公司的公告出现了控制权争夺的信号？](../features/en/control-contest.md)
- [过去一个月有哪些公司发布了停产公告？](../features/en/risk-events.md)

<details>
<summary>回答示例 · Wemade 股份转让</summary>

公告披露时，朴瓘镐（박관호）持股 **39.33%**，Neopulse 持股 **0.92%**。若按公告条款完成交易，两者的持股比例将分别变为 **0%** 和 **40.25%**。点选股东即可在两张环形图中同时突出显示其持股。 [公告原文](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260630900888)

</details>

---

<a name="opm-tools"></a>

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

</details>

### 版权与许可证

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](../../LICENSE)

商业使用需另行签订许可协议。[联系](mailto:gunhoqw20@gmail.com)
