# OpenProxy MCP

OpenProxy 可以帮你在聊天中查阅和比较韩国上市公司的公告。连接 ChatGPT 或 Claude 后，直接输入公司名称和问题，就能了解业绩、持股变化或股东大会议案，并查看回答所依据的公告原文。

<a name="-快速开始"></a>

<details>
<summary>首次使用 · 连接你的 AI</summary>

在 [OpenDART](https://opendart.fss.or.kr/) 免费申请 API 密钥。在 AI 应用的连接器设置中，将名称设为 `open-proxy-mcp`，把下方地址中的 `YOUR_DART_KEY` 替换为你的密钥。含密钥的地址只填在连接器设置中。

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

打开新聊天，问“给我看看三星电子最近的三份公告”，即可检查连接。

[Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) · [ChatGPT](https://developers.openai.com/api/docs/guides/developer-mode) · [Perplexity](https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors.html)

</details>

## 你想了解什么？

<details>
<summary>这家公司靠什么赚钱？近几年业绩如何？</summary>

> 韩华解决方案的哪项业务收入最高？也给我看看过去三年的营业利润。

可以按业务板块查看收入和利润，还可以区分已公布的业绩和未来的盈利预测。

[业务板块](../features/en/business-details.md) · [财务业绩](../features/en/financials.md)

</details>

<details>
<summary>股价比过去贵吗？收益率跑赢大盘了吗？</summary>

> NAVER 目前的市盈率和历史相比算高吗？过去一年的收益率与 KOSPI 相比怎样？

可以按利润或净资产衡量估值，也可以比较同一时期的个股与指数收益率。

[估值指标](../features/en/price_multiple_data.md)

</details>

<details>
<summary>谁持有多少股份？公司给了股东哪些回报？</summary>

> Wemade 的股份转让协议履行前后，各股东的持股比例会怎样变化？

点击股东，两张环形图会同时突出该股东在转让前和预计履约后的持股比例。还可以查询分红、股份回购和注销情况。

[持股变化](../features/en/ownership.md) · [股东回报](../features/en/shareholder-return.md)

</details>

<a name="在同一张表里比较多家公司的投票建议"></a>

<details>
<summary>股东大会有哪些议案值得仔细看？</summary>

> 帮我分析 Cammsys 和 Dentium 的临时股东大会议案。

点击公司行中的反对建议数，即可查看相关议案和理由。对于章程修订，还可以对照新旧条文，查看哪些条款合并表决。

[投票建议比较与 Excel 导出](../features/en/proxy-voting.md) · [议案与章程修订](../features/en/meeting-agenda.md)

</details>

<details>
<summary>最近的公告中有哪些变化值得关注？</summary>

> 这周有哪些公司的公告出现了控制权争夺的信号？

可以查找要约收购、征集投票代理权和诉讼等事件，再打开公告核对公司和发布日期。

[控制权争夺公告](../features/en/control-contest.md)

</details>

<details>
<summary>工具目录与项目信息</summary>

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

使用条款和商业用途见[许可证](../../LICENSE)，报告安全问题请参阅[安全政策](../../SECURITY.md)。投票建议为草案，使用者需结合公告原文审阅。

gunhoqw20@gmail.com

</details>

[英文使用手册 PDF](../manual/OpenProxy_User_Guide.pdf) · [한국어](../../README.md) · [English](README.en.md)
