<h1 align="center">OpenProxy MCP</h1>

<p align="center">ChatGPT와 Claude에서 한국과 미국 상장사의 실적, 지분, 공시를 물어보고 근거 원문까지 확인하세요.<br>한국 상장사는 주총 안건과 의결권 분석도 받을 수 있습니다.</p>

<p align="center">
<a href="#opm-start"><picture>
  <source media="(prefers-color-scheme: dark) and (prefers-reduced-motion: reduce)" srcset="docs/readme/images/opm-hero-ko-dark-still.webp">
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/images/opm-hero-ko-dark.svg">
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/images/opm-hero-ko-light-still.webp">
  <img alt="AI가 사업보고서 더미에서 한 장을 꺼내 삼성전자 반도체 부문의 매출과 영업이익을 비추는 그림" src="docs/readme/images/opm-hero-ko-light.svg">
</picture></a>
</p>

<div align="center">

**[시작하기](#opm-start) · [질문 예시](#opm-capabilities) · [사용 설명서 PDF](docs/manual/OpenProxy_사용설명서.pdf)**

[English](docs/readme/README.en.md) · [简体中文](docs/readme/README.zh-CN.md)

[![Stars](https://img.shields.io/github/stars/MarcoYou/open-proxy-mcp?label=stars&color=f5c518&logo=github&logoColor=white)](https://github.com/MarcoYou/open-proxy-mcp)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/MarcoYou)

</div>

<a name="opm-start"></a>

## 🚀 빠른 시작

설치할 프로그램은 없습니다. 아래 한 줄을 쓰고 있는 AI에 붙여 넣으세요. ChatGPT, Claude, Claude Code, Codex 어디서나 됩니다.

```text
OpenProxy MCP 연결을 도와줘. 먼저 이 문서를 읽어줘: https://raw.githubusercontent.com/MarcoYou/open-proxy-mcp/main/INSTALL.md
```

AI가 [연결 안내](INSTALL.md)를 읽고 누를 곳을 한 단계씩 알려 줍니다. 명령으로 설정하는 앱에서는 실행할 명령을 만들어 줍니다. 인증키는 채팅에 적지 말고, 안내받은 자리에 직접 넣으세요.

직접 연결하려면 아래 순서를 따르세요. 이미 채팅 앱에 `open-proxy-mcp`가 있다면 **3단계**부터 시작하세요.

### 1. OpenDART 인증키 받기

금융감독원 공시를 조회할 때 쓰는 무료 키입니다. [OpenDART 인증키 신청](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do)에서 발급받으세요. 이미 발급받았다면 OpenDART의 **인증키 신청/관리 → 인증키 관리**에서 복사할 수 있습니다.

### 2. 채팅 앱에 연결하기

아래 주소를 복사한 뒤 `YOUR_DART_KEY` 부분만 내 인증키로 바꾸세요. 완성한 주소는 앱의 **서버 URL** 칸에 붙여 넣습니다. 이름은 `open-proxy-mcp`, 인증 방식은 **없음**을 선택하세요.

```text
https://open-proxy-mcp.fly.dev/mcp?opendart=YOUR_DART_KEY
```

> [!IMPORTANT]
> 완성한 주소에는 내 인증키가 들어 있습니다. 다른 사람에게 보내거나 공개된 곳에 올리지 마세요.

#### <img src="docs/readme/images/chatgpt-icon.png" alt="" width="20" height="20"> [ChatGPT](https://chatgpt.com/plugins)

휴대폰 앱이 아니라 웹 브라우저에서 추가하세요.

1. **+ → 사용자 지정 MCP 서버 추가**에서 이름과 서버 URL을 입력하세요. **인증 없음**을 선택하고 안내를 확인한 뒤 **플러그인으로 생성**을 누르고 설치하세요.

   설명 칸에는 아래 문장을 붙여 넣고, 아이콘 칸에는 그 아래 그림을 내려받아 올리세요. 둘 다 비워 두어도 됩니다.

   ```text
   한국과 미국 상장사의 실적, 주가, 지분, 배당, 주주총회를 공시 원문 링크와 함께 답합니다. 사용법: https://github.com/MarcoYou/open-proxy-mcp
   ```

   <a href="https://github.com/MarcoYou/open-proxy-mcp/raw/main/docs/readme/images/opm-icon.png"><img src="docs/readme/images/opm-icon.png" alt="서류 뒤에서 내다보는 공 모양의 OpenProxy MCP 아이콘" width="72" height="72"></a>

2. 채팅 입력창에 `@`를 입력하고 **open-proxy-mcp**를 선택한 뒤 질문하세요. 선택하지 않으면 웹 검색으로 답할 수도 있습니다.

#### <img src="docs/readme/images/claude-icon.png" alt="" width="20" height="20"> [Claude](https://claude.ai/customize/connectors)

무료 요금제에서는 커스텀 커넥터를 하나만 추가할 수 있습니다.

1. **추가 → 커스텀 커넥터 추가**에서 이름과 서버 URL을 입력하세요. **계속**을 누르고 로그인 없이 추가하세요.
2. 새 채팅 입력창의 `+`를 누르고 **커넥터** 또는 **플러그인**에서 **open-proxy-mcp**를 켜세요.

### 3. 첫 질문하기

채팅창에 이렇게 물어보세요.

> 삼성전자의 부문별 매출 알려줘

미국 회사도 같은 방법으로 물어보세요.

> 엔비디아 분기별 매출이랑 영업이익 어떻게 변했어?

답변에 `open-proxy-mcp`를 사용했다는 표시와 공시 링크가 함께 나오면 연결된 것입니다.

<details>
<summary>답이 나오지 않거나 웹 검색으로 답한다면</summary>

- 채팅 입력창에서 **open-proxy-mcp**가 켜져 있는지 확인하세요.
- 주소에 빈칸이나 줄바꿈이 들어가지 않았는지, 인증키를 끝까지 복사했는지 확인하세요.
- 새로 나온 기능이 보이지 않으면 연결을 새로 고친 뒤 새 채팅을 여세요. ChatGPT는 [플러그인](https://chatgpt.com/plugins)에서 open-proxy-mcp를 열고 **새로 고침**(Refresh)을 누르고, Claude는 [커넥터](https://claude.ai/customize/connectors)에서 open-proxy-mcp를 골라 점 세 개 메뉴의 **Refresh tools list**를 누릅니다.
- 그래도 안 되면 [이슈](https://github.com/MarcoYou/open-proxy-mcp/issues)에 질문과 시각을 남겨 주세요. 인증키와 완성한 주소는 적지 마세요.

</details>

<a name="opm-questions"></a>
<a name="opm-capabilities"></a>

## 이런 것을 물어보세요

### 실적과 주가 비교

- 삼성전자, SK하이닉스, 한미반도체 분기 실적을 비교해줘.
- SK하이닉스 2026년 영업이익 추정치가 석 달 사이 얼마나 바뀌었어?
- 삼성전자 지금 PER이 지난 3년에 비해 높은 편이야?
- 지난 1년 삼성전자랑 SK하이닉스 중 누가 더 올랐어? 코스피랑도 비교해줘.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/readme/images/earnings-compare-ko-phone-dark.png">
  <source media="(max-width: 600px)" srcset="docs/readme/images/earnings-compare-ko-phone.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/images/earnings-compare-ko-dark.png">
  <img src="docs/readme/images/earnings-compare-ko.png" alt="삼성전자, SK하이닉스, 한미반도체의 2026년 3분기 매출, 영업이익, 이익률을 비교하고 SK하이닉스의 분기별 차트를 연 화면" width="720">
</picture>

목록에서 회사를 고르면 그 회사의 차트가 열리고, 차트는 그림으로 복사할 수 있습니다. 확정 실적, 잠정 발표, 시장 추정치는 구분해 보여 줍니다. [실적 자세히 보기](docs/features/financials.md) · [밸류에이션 자세히 보기](docs/features/price_multiple_data.md)

### 사업 부문과 제품별 매출

- 삼성전자 2025년 DX랑 DS 부문 매출과 영업이익이 각각 얼마야?
- HD현대일렉트릭 2025년 제품별 매출이 어떻게 돼?
- 주성엔지니어링 2025년 수출 비중 얼마야?

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/images/samsung-segment-chat.jpg">
  <img src="docs/readme/images/samsung-segment-chat-full.webp" alt="삼성전자 2025년 DX·DS 부문 매출과 영업이익을 비교한 Claude 채팅 화면">
</picture>

재무제표 주석의 부문별 실적과 사업보고서의 매출표를 읽습니다. [삼성전자 사업보고서](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820) · [매출 구분 자세히 보기](docs/features/business-details.md)

### 미국 기업과 SEC 공시

- 엔비디아 경영진은 실적 변화를 어떻게 설명했어?
- 애플 매출 주석에서 아이폰과 서비스 매출을 보여줘.
- TSMC가 최근에 낸 공시는 무슨 내용이야?
- SK하이닉스를 언급한 8-K를 찾아줘.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/readme/images/us-earnings-ko-phone-dark.png">
  <source media="(max-width: 600px)" srcset="docs/readme/images/us-earnings-ko-phone.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/images/us-earnings-ko-dark.png">
  <img src="docs/readme/images/us-earnings-ko.png" alt="엔비디아의 분기별 매출과 영업이익 차트. 2026년 10월 마감 분기 매출 1,158억 달러, 영업이익 775억 달러로 1년 전의 두 배가 넘는다" width="720">
</picture>

숫자의 근거를 물으면 해당 분기의 공시 원문을 엽니다. 내부자 거래, 대량보유, 기관투자자의 보유 종목은 표로 정리합니다.

### 시장 전체에서 공시 찾기

- 2026년 12월에 매출의 30%가 넘는 수주를 공시한 회사를 찾아줘.
- 최근 일주일 동안 공급계약을 공시한 회사는 어디야? 계약금액이랑 같이 보여줘.
- 최근 한 달 동안 자사주 소각을 공시한 회사들만 모아줘.

> **답 예시** (2027년 1월 1일 조회) · 2026년 12월에 나온 새 계약 292건 가운데 매출의 30%가 넘는 것으로 확인된 계약은 32건입니다. 기가비스 540억원(매출의 103%), S-Oil 28.5조원(83%), 삼성E&A 3.6조원(40%) 등이며, 계약마다 공시 원문 링크가 붙습니다.

### 수주와 계약

- HD한국조선해양은 2026년 9월 말에 수주잔고가 얼마나 남아 있었어?
- 유한양행이 2026년에 새로 맺은 공급계약을 기간과 함께 보여줘.

> **답 예시** · HD한국조선해양의 2026년 9월 말 수주잔고는 연결 기준 85.51조원입니다. 조선 72.36조원, 해양플랜트 1.37조원, 기타 11.78조원입니다. [분기보고서](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000939)

OpenDART가 항목별로 제공하지 않는 내용은 공시 본문과 표에서 읽습니다.

### 지분, 배당, 자사주

- 위메이드 주식양수도 계약이 끝나면 누가 최대주주가 돼? 지분은 얼마나 바뀌어?
- 삼성전자 보통주 한 주를 2025년 내내 갖고 있었다면 배당금이 얼마야?
- 현대차가 2026년에 사들인 자사주는 얼마나 되고, 몇 주를 소각하기로 했어?

최대주주 본인의 지분과 특수관계인을 포함한 지분을 구분합니다. 자사주는 이사회 결정과 실제 집행을 나눠 봅니다. [지분 자세히 보기](docs/features/ownership.md) · [주주환원 자세히 보기](docs/features/shareholder-return.md)

### 투자자가 들고 있는 종목

- 얼라인파트너스가 5% 넘게 들고 있는 종목을 보여줘.
- 행동주의 투자자 여러 곳이 함께 들고 있는 회사는 어디야?
- 한샘의 5% 주주 가운데 행동주의 투자자가 있어?

> **답 예시** (2027년 1월 1일 조회) · 행동주의 투자자 세 곳이 저마다 5% 넘게 들고 있는 회사는 네 곳입니다.
>
> - **가비아**: 미리캐피탈 24.17%, 얼라인파트너스 14.29%, 검슈캐피탈 6.75%
> - **글로벌텍스프리**: 미리캐피탈 9.68%, VIP자산운용 5.17%, 애셋밸류인베스터스 5.15%
> - **스틱인베스트먼트**: 미리캐피탈 26.88%, 얼라인파트너스 8.36%, 페트라자산운용 5.09%
> - **슈프리마**: 달튼인베스트먼트 9.10%, 미리캐피탈 6.37%, 애셋밸류인베스터스 5.12%

회사가 아니라 투자자 이름으로 물어도 됩니다. 5% 대량보유 보고에서 보유 종목과 지분율, 보유 목적을 찾습니다. 행동주의 투자자는 공개서한, 주주제안, 표 대결 등에 나선 사실을 언론 보도로 확인한 국내외 55곳입니다(2027년 1월 기준). 5% 아래로 들고 움직인 곳은 기사와 함께 따로 보여 줍니다. [투자자로 찾기 자세히 보기](docs/features/ownership.md#투자자-이름으로-찾기)

### IR 자료와 밸류업 계획 원본

- SK하이닉스 2026년 3분기 IR 자료를 줘.
- 삼성증권 기업가치 제고계획을 보여줘.

PDF 원본을 열고 궁금한 내용이 있는 쪽을 읽습니다. 자료를 공개하지 않거나 찾지 못한 회사는 그렇다고 알려 드립니다.

<a name="여러-회사의-의결권을-비교하려면"></a>

### 주주총회 안건과 의결권

- 삼성전자 2026년 정기주총에 어떤 안건이 올라왔고 결과는 어땠어?
- 삼성전자랑 SK하이닉스 2026년 정기주총에서 반대를 권고할 만한 안건이 있었어? 이유도 알려줘.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/images/korea-zinc-agm-chat.jpg">
  <img src="docs/readme/images/korea-zinc-agm-chat-full.webp" alt="고려아연 2026년 정기주총의 쟁점을 묻자 채팅에 표결 결과 앱이 열리고, 안건을 눌러 찬성률과 가결·부결 이유를 보는 장면. 이사 5인 선임안은 62.9%로 가결, 6인 선임안은 52.2%로 부결">
</picture>

안건별 찬성·반대·검토 권고를 비교표로 보고 엑셀로 저장할 수 있습니다. 정관 변경안은 조항별로 바뀌기 전과 뒤의 문구를 나란히 보여 줍니다. 권고는 사람이 검토하지 않은 초안이며, 투표를 대신 보내지 않습니다. [고려아연 정기주총 결과 공시](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260325800010) · [의결권 분석 자세히 보기](docs/features/proxy-voting.md)

<a name="opm-tools"></a>

## 더 알아보기

- [사용 설명서 PDF](docs/manual/OpenProxy_사용설명서.pdf): 분석 사례와 따라 할 질문
- [복사해서 쓰는 질문과 예약 예시](docs/routines/research-recipes.md): 아침 공시 브리핑, 관심 종목 새 공시 확인 등
- [데이터와 근거](docs/ARCHITECTURE.md): 자료의 출처와 읽는 기준
- [도구 안내](wiki/tools/README.md): 도구마다 답할 수 있는 내용. 이름을 외울 필요는 없습니다. 평소처럼 질문하면 AI가 고릅니다.

### 기존 설치와 연결

채팅 앱에 등록한 OpenProxy 주소와 OpenDART 키는 그대로 쓸 수 있습니다. 직접 설치해 쓰던 버전은 [마지막 공개 서버 소스](https://github.com/MarcoYou/open-proxy-mcp/tree/8e71f134a5dab18fefed8de2fad7613d9b7516a0)에서 확인할 수 있습니다. [Glama의 기존 소스 목록](https://glama.ai/mcp/servers/MarcoYou/open-proxy-mcp)도 이 공개 배포본 계열을 가리킵니다. 현재 운영 기능은 위의 원격 MCP 주소에서 제공합니다.

### 저작권과 라이선스

Copyright (c) 2026 [OpenProxy AI](https://github.com/MarcoYou/open-proxy-mcp) · [PolyForm Noncommercial License 1.0.0](LICENSE)

상업적 사용은 별도 라이선스 계약이 필요합니다. [문의](mailto:gunhoqw20@gmail.com)
