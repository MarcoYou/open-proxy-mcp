<h1 align="center">OpenProxy MCP</h1>

<p align="center">在 ChatGPT 或 Claude 中查询韩国和美国上市公司的业绩、持股情况和公告，并查看回答所依据的原文。<br>韩国上市公司还可以查看股东大会议案和投票分析。</p>

<p align="center">
<a href="#opm-start"><picture>
  <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="images/opm-hero-en-dark-still.webp">
  <source media="(prefers-color-scheme: dark)" srcset="images/opm-hero-en-dark.svg">
  <source media="(prefers-reduced-motion: reduce)" srcset="images/opm-hero-en-light-still.webp">
  <img alt="AI 从一叠公告中抽出一页，标出英伟达的营业利润" src="images/opm-hero-en-light.svg">
</picture></a>
</p>

<div align="center">

**[开始使用](#opm-start) · [提问示例](#opm-capabilities) · [英文使用手册 PDF](../manual/OpenProxy_User_Guide.pdf)**

[한국어](../../README.md) · [English](README.en.md)

[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

</div>

<a name="opm-start"></a>

## 🚀 快速开始

无需安装任何程序。把下面这一行粘贴到您使用的 AI 中即可，ChatGPT、Claude、Claude Code 和 Codex 都适用。

```text
请用中文帮我连接 OpenProxy MCP。先阅读这份指南：https://raw.githubusercontent.com/MarcoYou/open-proxy-mcp/main/docs/readme/INSTALL.zh-CN.md
```

AI 会阅读[连接指南](INSTALL.zh-CN.md)，一步一步告诉您点击哪里。对于用命令设置的应用，它会准备好要运行的命令。请勿在聊天中输入密钥，请按指南所示自行填写。

如需手动连接，请按以下步骤操作。如果聊天应用中已有 `open-proxy-mcp`，可直接从**第 3 步**开始。

### 1. 获取 OpenDART 密钥

这是查询韩国金融监督院公告时使用的免费密钥。请先[申请 OpenDART 密钥](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do)。如果已有密钥，可以在 OpenDART 的 **인증키 신청/관리 → 인증키 관리**（密钥管理）中复制。

### 2. 连接聊天应用

复制下面的地址，将 `YOUR_DART_KEY` 替换为自己的密钥，然后把完整地址粘贴到应用的**服务器 URL** 栏。名称填 `open-proxy-mcp`，身份验证方式选 **None（无）**。

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

> [!IMPORTANT]
> 完整地址中包含您的个人密钥。请勿发送给他人或发布到公开场合。

#### <img src="images/chatgpt-icon.png" alt="" width="20" height="20"> [ChatGPT](https://chatgpt.com/plugins)

请在网页浏览器中添加，不要使用手机应用。

1. 点击 **+ → Add custom MCP server**，填写名称和服务器 URL。选择 **No authentication**，阅读提示，点击 **Create as a plugin** 并安装。

   在说明栏粘贴下面这句话，在图标栏上传其下方的图片（先下载）。两栏都可以留空。

   ```text
   查询韩国和美国上市公司的业绩、股价、持股、分红和股东大会，并附上公告原文链接。使用说明：https://github.com/MarcoYou/open-proxy-mcp
   ```

   <a href="https://github.com/MarcoYou/open-proxy-mcp/raw/main/docs/readme/images/opm-icon.png"><img src="images/opm-icon.png" alt="OpenProxy MCP 图标：从公告后面探出头的圆球" width="72" height="72"></a>

2. 提问前，在输入框键入 `@` 并选择 **open-proxy-mcp**。如果不选择，ChatGPT 可能会通过网页搜索作答。

#### <img src="images/claude-icon.png" alt="" width="20" height="20"> [Claude](https://claude.ai/customize/connectors)

免费版只能添加一个自定义连接器。

1. 点击 **Add → Add custom connector**，填写名称和服务器 URL。点击 **Continue**，选择 **No sign in** 后完成添加。
2. 在新对话的输入框点击 `+`，在 **Connectors** 或 **Plugins** 中启用 **open-proxy-mcp**。

### 3. 提出第一个问题

在聊天框中试着问：

> 三星电子各业务部门的营收是多少？

美国公司也可以这样提问。

> 英伟达的季度营收和营业利润有什么变化？

如果回答中显示使用了 `open-proxy-mcp` 并附有公告链接，就说明连接成功。

<details>
<summary>没有回答，或者回答来自网页搜索？</summary>

- 确认输入框中已启用 **open-proxy-mcp**。
- 确认地址中没有空格或换行，并且密钥已完整复制。
- 如果图表仍为韩文，或看不到新功能，请刷新连接后打开新对话。ChatGPT：在[插件](https://chatgpt.com/plugins)中打开 open-proxy-mcp，点击 **Refresh**。Claude：在[连接器](https://claude.ai/customize/connectors)中选择 open-proxy-mcp，打开三点菜单，点击 **Refresh tools list**。
- 如果仍然无法使用，请在 [Issues](https://github.com/MarcoYou/open-proxy-mcp/issues) 中写明您的问题和提问时间。请勿填写密钥或完整地址。

</details>

<a name="opm-questions"></a>
<a name="opm-capabilities"></a>

## 可以这样提问

### 比较业绩和股价

- 比较三星电子、SK 海力士和韩美半导体的季度业绩。
- SK 海力士 2026 年营业利润的预测值在过去三个月里变化了多少？
- 三星电子现在的市盈率跟过去三年相比算高吗？
- 过去一年三星电子和 SK 海力士谁涨得更多？跟同期 KOSPI 指数比呢？

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="images/earnings-compare-zh-phone-dark.png">
  <source media="(max-width: 600px)" srcset="images/earnings-compare-zh-phone.png">
  <source media="(prefers-color-scheme: dark)" srcset="images/earnings-compare-zh-dark.png">
  <img src="images/earnings-compare-zh.png" alt="比较三星电子、SK 海力士和韩美半导体 2026 年第三季度的营收、营业利润和利润率，并打开 SK 海力士的季度图表" width="720">
</picture>

从列表中选择公司，即可打开该公司的图表，图表可以复制为图片。正式财报、业绩快报和分析师预测会分开显示。用中文提问时，季度业绩、美国公司和股价涨跌幅的图表也会以中文显示。其他界面目前仍为韩文，下方的股东大会视频为中文译版。[业绩指南（英文）](../features/en/financials.md) · [估值指南（英文）](../features/en/price_multiple_data.md)

### 查看各部门和各类产品的销售额

- 三星电子 2025 年 DX 和 DS 两个部门的营收和营业利润分别是多少？
- HD 现代电气 2025 年各类产品的销售额是多少？
- Jusung Engineering 2025 年的出口占销售额多少？

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/samsung-segment-chat-zh-still.webp">
  <img src="images/samsung-segment-chat-zh.webp" alt="Claude 对话中对比三星电子 DX 和 DS 部门 2025 年营收和营业利润">
</picture>

数据取自财务报表附注中的分部业绩和年报中的销售明细表。[三星电子年度报告](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820) · [销售明细指南（英文）](../features/en/business-details.md)

### 查看美国公司和 SEC 公告

- 英伟达管理层如何解释业绩变化？
- 从苹果财报的收入附注中查看 iPhone 和服务收入。
- 台积电最近提交的公告是什么内容？
- 查找提到 SK 海力士的 8-K 公告。

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="images/us-earnings-zh-phone-dark.png">
  <source media="(max-width: 600px)" srcset="images/us-earnings-zh-phone.png">
  <source media="(prefers-color-scheme: dark)" srcset="images/us-earnings-zh-dark.png">
  <img src="images/us-earnings-zh.png" alt="图表：英伟达各季度营收和营业利润。截至 2026 年 10 月的季度，营收为 1,158 亿美元，营业利润为 775 亿美元，均超过一年前的两倍" width="720">
</picture>

追问数字的出处，即可打开该季度的公告原文。内部人交易、大额持股和机构投资者的持仓会整理成表格。

### 在全市场查找公告

- 2026 年 12 月有哪些公司披露了金额超过销售额 30% 的合同？
- 最近一周有哪些公司披露了供货合同？合同金额分别是多少？
- 最近一个月有哪些公司发布了注销库存股的公告？

> **回答示例**（2027 年 1 月 1 日查询）· 2026 年 12 月披露的 292 份新合同中，已确认有 32 份金额超过公司销售额的 30%，包括 GigaVis 540 亿韩元（销售额的 103%）、S-Oil 28.5 万亿韩元（83%）和三星 E&A 3.6 万亿韩元（40%）。每份合同都附有公告原文链接。

### 查看在手订单和合同

- HD 韩国造船海洋 2026 年 9 月底还有多少在手订单？
- 列出柳韩洋行 2026 年新签的供货合同及合同期限。

> **回答示例** · HD 韩国造船海洋 2026 年 9 月底的合并在手订单为 85.51 万亿韩元，其中造船 72.36 万亿韩元，海洋工程 1.37 万亿韩元，其他 11.78 万亿韩元。[季度报告](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000939)

对于 OpenDART 未单独提供的项目，OpenProxy 会从公告正文和表格中读取。

### 查看持股、分红和股份回购

- 娱美德的股份转让完成后，谁会成为第一大股东？持股比例会怎么变？
- 持有一股三星电子普通股，2025 财年一共能分到多少股息？
- 现代汽车 2026 年回购了多少股，又决定注销多少股？

第一大股东单独持有的股份与包含关联方的合计持股分开显示。股份回购区分董事会决议和实际执行情况。[持股指南（英文）](../features/en/ownership.md) · [股东回报指南（英文）](../features/en/shareholder-return.md)

### 查看投资者持有的股票

- Align Partners 持股超过 5% 的股票有哪些？
- 有哪些公司同时被多家激进投资者持有？
- 汉森（Hanssem）持股 5% 以上的股东中有激进投资者吗？

> **回答示例**（2027 年 1 月 1 日查询）· 有四家公司同时被三家激进投资者持股超过 5%。
>
> - **Gabia**：Miri Capital 24.17%，Align Partners 14.29%，Gumshoe Capital 6.75%
> - **Global Tax Free**：Miri Capital 9.68%，VIP Asset Management 5.17%，Asset Value Investors 5.15%
> - **STIC Investments**：Miri Capital 26.88%，Align Partners 8.36%，Petra Capital Management 5.09%
> - **Suprema**：Dalton Investments 9.10%，Miri Capital 6.37%，Asset Value Investors 5.12%

除了公司名称，也可以用投资者名称提问。OpenProxy 会从韩国的 5% 大额持股报告中查找其持有的股票、持股比例和持股目的。激进投资者名单收录了 55 家韩国和海外投资者（截至 2027 年 1 月），其公开信、股东提案、投票权争夺等行动均有媒体报道可查。持股不足 5% 时采取的行动会附上新闻报道，单独列出。[按投资者查询指南（英文）](../features/en/ownership.md#search-by-investor)

### 打开 IR 资料和企业价值提升计划的原件

- 提供 SK 海力士 2026 年第三季度的 IR 资料。
- 查看三星证券的企业价值提升计划。

打开 PDF 原件，并阅读与问题相关的页面。如果公司没有公开资料或无法找到，会如实说明。

<a name="在同一张表里比较多家公司的投票建议"></a>

### 查看股东大会议案和投票建议

- 三星电子 2026 年的年度股东大会有哪些议案？表决结果如何？
- 三星电子和 SK 海力士 2026 年的年度股东大会上，有没有应建议投反对票的议案？理由是什么？

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="images/korea-zinc-agm-chat-zh-still.webp">
  <img src="images/korea-zinc-agm-chat-zh.webp" alt="场景：询问高丽锌业 2026 年度股东大会的争议议案后，对话中打开表决结果应用，点开议案即可查看赞成率和通过或否决的原因。选举五名董事的议案以 62.9% 通过，选举六名董事的议案以 52.2% 被否决">
</picture>

可以在同一张表中比较各项议案的“赞成”“反对”“需进一步审查”建议，并导出为 Excel 文件。章程修订案会逐条对照新旧条款。投票建议是未经人工审核的草案，OpenProxy 不会代您投票。[高丽锌业股东大会决议公告](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260325800010) · [投票分析指南（英文）](../features/en/proxy-voting.md)

<a name="opm-tools"></a>

## 了解更多

- [英文使用手册 PDF](../manual/OpenProxy_User_Guide.pdf)：分析案例和可以直接使用的问题
- [可复制的问题和定时示例](../routines/research-recipes.zh-CN.md)：早间公告简报、关注公司的新公告等
- [数据与依据](../ARCHITECTURE.zh-CN.md)：资料来源和阅读标准
- [工具指南](../../wiki/tools/README.zh-CN.md)：各工具能回答的内容。无需记住工具名称，像平常一样提问，AI 会选择合适的工具。

### 已有连接和独立安装

聊天应用中已保存的 OpenProxy 地址和 OpenDART 密钥可继续使用。独立安装的用户可以查看[最后公开的服务器源码](https://github.com/MarcoYou/open-proxy-mcp/tree/8e71f134a5dab18fefed8de2fad7613d9b7516a0)。[Glama 原有的源码条目](https://glama.ai/mcp/servers/MarcoYou/open-proxy-mcp)也指向公开发行的源码。当前线上工具通过上方的远程 MCP 地址提供。

### 版权与许可证

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](../../LICENSE)

商业使用需另行签订许可协议。[联系](mailto:gunhoqw20@gmail.com)
