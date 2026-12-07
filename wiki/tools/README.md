---
type: readme
title: tools/ — 도구 카탈로그
updated: 2026-10-24
---

# 도구(Tool) 카탈로그

> OPM의 런타임 도구 목록입니다. 도구마다 **답해주는 정보가 다릅니다**. AI 에이전트는 질문에 맞는
> 도구를 스스로 골라 호출합니다. 사용자는 "○○기업 분석해줘"처럼 자연어로 물어보면 됩니다.
>
> 👤 처음이라면 → **[[guide/README]]** (사람용 안내서) · 용어는 [[guide/용어-첫걸음]] · 시스템 동작은 [[guide/architecture]]
> 각 도구의 입력·출력·데이터 출처는 도구 이름을 클릭하면 나옵니다. 「이런 질문에 답한다」류 자연어
> 예시도 각 도구 페이지의 **「사용법」·「이렇게 물어보세요」 절**에 있습니다(예전의 별도 예시 폴더는 여기로 흡수).
>
> **이 표가 도구 목록의 정본**입니다 — 루트 `README.md` 「Tool 구조」 표는 같은 분류로 이 표를 따르고,
> `wiki_index.md`·`guide/architecture.md` 는 여기로 링크만 합니다.

회사 식별 → 필요한 상세 → 누락 확인 → 중단·재시도 순서는
[도구를 연결해서 쓰는 법](../../docs/TOOL_CALLING.md)을 참고하세요.

## 도구 한눈에 — "무엇을 알고 싶을 때 무엇을 쓰나"

### 🏢 기본 — 회사 찾기
| 도구 | 무엇을 답하나 |
|---|---|
| [company](company.md) | 회사 식별 + 최근 공시 목록 — **모든 분석의 출발점** |

### 🔔 공시 스캔 · 검토
| 도구 | 무엇을 답하나 |
|---|---|
| [screener](screener.md) | [주가누르기방지법 후보·예외 조사](screener.md#주가누르기방지법-사전-점검) · 전체시장 공시 스크리너 / **아침 공시 디제스트** — 직전 실행 이후 뜬 주요 공시를 카드형(시총·유형·단계·정정·분모%·링크)으로. scan(싸게)+details(필요 건만 숫자) · **흐름 보기**(`view="흐름"`) — 밤마다 쌓는 공시 원장으로 업종 대분류·중분류별 새 공시를 직전 13주 평소와 비교(DART 0콜). 같은 결의의 배당 결정·배당 전용 기준일 공시는 카드 한 장으로 묶고, 자회사 공시는 표시(`subsidiary_matter`)하며, 유니버스 200종목 이하·기간 7일 이하면 상세(`details`)를 자동으로 켬 |
| [governance_screen](governance_screen.md) | **지정 기업 거버넌스 검토 파일럿** — 최대 30개사 공시 원문을 호출 LLM이 판독하고 근거·중요도별 검토 순서 반환. 사람 미검토·부분 근거 표시. 누락 항목은 건너뛰고 계속. `since`·`known_receipts` 증분 조회는 호출자가 실행하며 예약 작업·실제 투표 없음 |

### 🗳️ 주주총회 · 의결권
| 도구 | 무엇을 답하나 |
|---|---|
| [proxy_advice_portfolio](proxy_advice_portfolio.md) | 여러 회사의 의결권 권고·반대 안건과 준비 상태 비교 |
| [shareholder_meeting_notice](shareholder_meeting_notice.md) | 주총 **소집공고**(주총 전) — 안건·이사 후보·보수한도·정관 변경 · 공고 전 **이사회 소집결의**와 그 정정 이력(`scope="resolution"`) |
| [shareholder_meeting_results](shareholder_meeting_results.md) | 주총 **결과**(주총 후) — 안건별 가결/부결·찬반율 |
| [proxy_guideline](proxy_guideline.md) | **의결권 판단 기준 문서** — 위 판정 사유에 달리는 인용(「OPM Guideline §…」)의 원문. 회사·DART 무관, API 0회 |

### 💰 지분 · 재무 · 지배구조
| 도구 | 무엇을 답하나 |
|---|---|
| [ownership_structure](ownership_structure.md) | 지분 구조 — 최대주주·특수관계인·5% 대량보유·자사주. 100% 분해 표 아래에 분모(정기보고서 보통주 발행주식총수)의 출처(접수번호·결산기준일)와 최신 상장주식수 대조를 적음. 과거 시점(`as_of_date`)은 그 날까지 접수된 5% 보고와 결산월 기준 사업연도로 읽고, 최대주주(`top_holder`)는 공시가 「본인」으로 적은 행으로 정함 |
| [financial_metrics](financial_metrics.md) | 재무 지표 — 수익성·안정성·현금흐름·회계 리스크 (정기보고서 **확정치**). 분기 표에서 순이익이 영업이익의 1.3배를 넘으면 영업외손익·법인세 설명 줄을 붙이고, `accounts` 의 `sj_div=["IS"]` 는 단일 포괄손익계산서로 공시하는 회사에서 포괄손익계산서(CIS) 행으로 대체해 알림. 감사의견은 정확히 「적정」일 때만 깨끗한 의견으로 셈(「부적정」을 적정으로 세던 것 수정) |
| [provisional_earnings](provisional_earnings.md) | **영업(잠정)실적**(I002 공정공시) — 분기 잠정 매출·영업이익·순이익+YoY. 정기보고서보다 먼저 나오는 가장 빠른 실적. table_markdown primary + headline best-effort. 자동차 판매대수·조선 수주 등 비재무형도 커버. screener 연동. [기재정정] 표는 절·열 머리행으로 읽어 증감율(%)이나 정정전 값이 현재값으로 나가지 않고, 손익구조 변경 정정 공시도 최신 후보에 포함 |
| [business_details](business_details.md) | **"II.사업의 내용" 11필드**: 사업부문별 매출·영업이익 + **사업장·가동률·연구개발·수주·고객·원재료·제품가격** + **D-트랙(금융/REIT): 영업현황·재무건전성·투자부동산**(KSIC 게이트). segments 정형→저신뢰 시 원문 마크다운, 나머지는 **markdown-primary**. `period=latest` 기본(사업·반기·분기 중 최신), `bsns_year`+`reprt_code`로 특정 과거 시점 조회(시계열은 반복 호출). 매출 부문표·제품별 표에는 값의 **기간**(분기 단독·누계·연간·기간 미상)을 표기. KOSPI500 census 검증(사업의내용_ksic별양식) |
| [asset_holdings](asset_holdings.md) | **자산주·NAV 스크리닝** — 보유 자산(현금성·투자부동산·지분증권·관계기업) 티어 + **상장지분 시가마크** + 시총 대비 잉여자산/지분NAV 배수. "시총보다 보유 자산이 값진가"에 답함. 주석 원문을 못 읽으면 「기재 없음」이 아니라 「조회 실패」로 표시하고 지분 NAV 를 비움 |
| [price_multiple_data](price_multiple_data.md) | 상대가치 **배수** — PER·PBR·배당수익률, 기업·시장·섹터 시계열, 시장·섹터 선행 PER·PBR (구 `valuation`) |
| [ir_materials](ir_materials.md) | 공식 IR 발표자료 링크, 실적발표 PDF 쪽별 근거 |
| [forward_estimates_data](forward_estimates_data.md) | **컨센서스 포워드 추정치** — 내년·내후년 예상 매출·영업이익·EPS·PER/PBR/PSR·성장률 + 대조용 최근 실적. 애널리스트 추정 스냅샷(`fwd`), DART 아님. 커버리지 735/2,648종목(2026-10-17 스냅샷) · 회계연도별 시장·업종 합산 및 종목 순위(`fiscal_year`·`group_by`) · 유니버스 리비전 스크린(`universe=`, `window=1w·4w·12w·26w·52w`) · 리비전 이력 DB 52주(구간형 저장 뒤) · 종목 0개로 해석된 유니버스는 전 종목 표 대신 자료 없음(`no_data`)으로 답함 |
| [trading_data](trading_data.md) | 한국·미국 거시지표와 서울·전국 부동산 가격·거래량(`scope="macro"`), 거래·**규모** — 주가·시총·상장주식수 시계열, 시장·섹터 시총 집계, 단일시점 시세(OHLC·거래량), 시총 순위 목록(`scope="universe"`), **공식 지수**(`scope="index"` — 코스피 등의 최신 포인트·전일 대비·1주~1년 수익률), **국고채 1년 금리**(`scope="rate"`), **여러 종목 시세 순위표**(`scope="quote"` + `universe` — 등락률·거래대금·거래량 정렬, 52주 고가·저가·신고가). 업종 구성은 우선주를 뺀 보통주 기준 |
| [display_value_up](display_value_up.md) | 조회한 밸류업 이행 현황을 채팅에 표시 |
| [us_filings](us_filings.md) | 미국 회사의 공시 목록·제출 지연 사유·실적 근거 표·본문 항목·하위 절·재무제표 주석과 표 각주 |
| [us_market](us_market.md) | 미국 기업 분기 실적·주가·지수·국채 수익률을 질문할 때 조회해 차트와 표로 표시한다 |
| [supply_chain](supply_chain.md) | 품목별 주요 공급사·구매사·유통 경로와 원문을 채팅에서 확인한다 |
| [company_money_flows](company_money_flows.md) | 한 회사에서 출발해 누가 투자하고 서버 대금을 내는지 상대방 공시와 함께 추적한다 |
| [quarterly_earnings](quarterly_earnings.md) | 분기별 매출과 영업이익의 변화를 비교하고 같은 화면에서 영업이익률을 선택한다 |
| [compare_stock_returns](compare_stock_returns.md) | 두 회사 이상의 주가수익률과 지수를 한 차트에서 공통 거래일 기준으로 비교한다 |
| [meeting_agenda](meeting_agenda.md) | 주총 소집공고에서 상정한 안건을 읽고 주주제안 표식과 세부 안건을 채팅에서 확인한다 |
| [screen_low_pbr](screen_low_pbr.md) | 거래소 저PBR 공표 명단과 세법상 업종 예외 경계 후보를 구분해 회사별 근거를 펼쳐 본다 |
| [screen_shareholder_risk](screen_shareholder_risk.md) | 주주행동 점수의 전주 대비 상승 기업과 점수에 반영된 서한·공시 원문 |
| [screen_audit_reelections](screen_audit_reelections.md) | DART 본문검색에서 감사위원 분리선출 관련 중도퇴임 신고서를 찾아 사임 사유와 선임 내역의 성명·생년월을 대조한다 |
| [display_chart](display_chart.md) | 준비된 차트·정관·주총 안건·의결권 보고서를 채팅에 표시 |
| [performance_analysis](performance_analysis.md) | **성과 분석** — 종목·업종·순위·바스켓·블렌드와 **공식 지수 자체**(`target="코스피"`·`"지수:코스피 200"` — 지수 수익률·변동성·최대낙폭·샤프·시작·끝 지수 포인트)의 수익률·변동성·낙폭·샤프, 벤치마크 대비 초과수익·베타·알파(벤치마크의 변동성·낙폭·샤프·지수 포인트도 함께, 이력이 짧으면 **겹친 기간**으로 표기), 종목·업종 **기여 분해**와 업종 **Brinson 분해**를 부를 때 계산(가격 또는 세전 총수익, DART·KRX·ECOS 0콜). 업종 대상·「코스피 전체」 같은 계산 벤치마크는 우선주를 뺀 보통주 기준 |
| [corp_gov_report](corp_gov_report.md) | 기업지배구조보고서 — 15개 핵심지표 준수 여부 + 서식 표 11종(이사회 구성·출석률·겸직·안건별 찬반) |
| [director_board](director_board.md) | 이사회/개별 이사 — 인당보수·보수한도 소진율·재직/사퇴 변동·개별보수·미등기·이사회 출석률·원문 각주 해소·보수 산정기준(pay_criteria, 정형API 하이브리드 검증) |

### 🎁 주주환원 · 자본
| 도구 | 무엇을 답하나 |
|---|---|
| [dividend_disclosure](dividend_disclosure.md) | 배당 **공시 원문** — 배당금·총액·배당성향·추이 (실시간). 분기배당은 결정공시 표와 누적차분 표가 같은 귀속 분기(기준일 당일 또는 그 이전에 끝난 가장 최근 회계 분기)로 적고, 앞 보고서가 비면 한 분기로 적지 않고 합산으로 표시. `year` 를 안 주면 결산월 기준 끝난 최신 사업연도를 쓰고, 비12월 결산의 배당결정은 결산 종료연도로 묶으며, 종류주식 DPS 가 보통주를 덮지 않음 |
| [dividend_data](dividend_data.md) | 확정 배당 시계열·조건 스크리닝·시장/섹터 집계 — DART 정기보고서 전수 수집본(코스피 약 830사 × FY2020~, 매주 갱신) + 결정공시 횟수 집계(코스피·온전한 해만). 스크리닝은 **현재가 기준 배당수익률**(`min_yield`·`sort=yield`, 표에 기준 주가일) 거르기·정렬 지원. 결정공시 횟수의 사업연도는 비12월 결산도 결산 종료연도로 부름 |
| [treasury_share](treasury_share.md) | 자기주식 — 취득·처분·소각·신탁 |
| [value_up](value_up.md) | 기업가치 제고(밸류업) 계획과 이행 현황 |
| [shareholder_commitment](shareholder_commitment.md) | 밸류업·배당·소각 **약속 vs 실제 이행** 추적 (연중 스튜어드십) — 자사주소각 장부가 손익 계산 |
| [corporate_restructuring](corporate_restructuring.md) | 합병·분할·주식교환·이전 |
| [dilutive_issuance](dilutive_issuance.md) | 유상증자·전환사채(CB)·신주인수권부사채(BW)·감자 (지분 희석) |

### ⚔️ 분쟁 · 거래 · 리스크
| 도구 | 무엇을 답하나 |
|---|---|
| [proxy_contest](proxy_contest.md) | 경영권 분쟁 신호 — 위임장·소송·5% 경영참여·공개매수 본문(`scope=tender_offer`). 지분 맥락의 명부상 최대주주는 공시가 「본인」으로 적은 행 |
| [corporate_deals](corporate_deals.md) | 회사·지분 인수/매각 (계열사 출자·회수) |
| [order_contracts](order_contracts.md) | 수주·공급계약 (체결·해지, 매출 대비 규모) |
| [risk_events](risk_events.md) | 리스크 사건 — 중대재해·횡령배임·생산중단·거래정지·상장적격성·파산·연체·불성실공시법인·소송·자본잠식 |
| [financial_notes](financial_notes.md) | **금융사 재무제표 주석 원형 추출** — 사용제한 예치금·담보제공자산(→unencumbered cash)과 투자자산 유형별 구성 FVPL·FVOCI·상각후원가(→유형별 헤어컷). 연결/별도·시점·축·단위·뺄 계정을 판정해 함께 낸다 |
| [director_news](director_news.md) | 이사 후보 **부정 뉴스** 점검 — 공시에 안 나오는 횡령·배임·제재를 훑는다. 동명이인은 가르지 못한다 |

### 🔗 근거 · 참조
| 도구 | 무엇을 답하나 |
|---|---|
| [evidence](evidence.md) | 공시 원문 링크 (접수번호 → DART 열람 URL) |
| [law_lookup](law_lookup.md) | 정관↔법령 양방향 조회 — 정관 조항/키워드 → 관련 법령 조문(전문), 또는 법조문 → 관련 정관 변경유형·우회·안건. 상법·자본시장법·공정거래법·외부감사법 + 지배구조법·상증세법·금융지주회사법·금산법·은행법·보험업법 원문(10법). **회사·DART 무관** |

> 🛑 **여기서 읽기를 멈춰도 됩니다 — 아래는 tool 페이지를 쓰는 개발자용**입니다. 사람용 개요는 위 표와
> [[guide/README]]·[[guide/architecture]] 로 충분합니다.

---

# 개발자 · AI용 상세

> 아래는 도구 설계·성능·데이터 출처 등 기술 상세입니다. 각 도구 1페이지는 통일된 형식(아래 schema)을 따릅니다.
>
> 도구–공시 채널 매핑은 아래 「데이터 소스 매트릭스」와 각 페이지 frontmatter `data_source`, 도구별 DART 콜 수는
> 각 페이지 「외부 호출」 절이 정본이다. 옛 시각 자료(17-tool 시점 도식·PPT·콜 budget 표)는 storage
> `wiki-private/archive/opm-wiki-tools/`·`decks/opm-wiki-diagrams/` 로 이관(260902).

## 각 도구 페이지 통일 schema

```yaml
---
type: tool
title: <tool_name>
domain: data | action | reference   # 실제 쓰이는 값은 이 셋뿐 (260817 정리 — 아래 통계표가 SSOT)
scope: [...]                 # 지원 scope list
data_source: [...]           # DART API / KIND / Naver / 정적 JSON
related_disclosures: [...]   # rules/disclosures/ link
related_concepts: [...]      # rules/concepts/ link
related_decisions: [...]     # decisions/ link
related_audits: [...]        # private storage wiki-private/architecture/audits/ (public 엔 없다 — lint 는 storage 가 옆에 있을 때만 검사)
created: 2026-05-01
---
```

본문 섹션: 1. 한 줄 요약 · 2. 사용법(자연어 예시) · 3. 입력 인자 · 4. 출력 schema · 5. Data sources
(호출 횟수) · 6. 파싱 전략(XML 단독·한계·regression audit) · 7~10. 관련 공시/개념/결정/audit
link · 11. 알려진 issue·TODO · 12. 변경 이력. (도메인 개념·공시 본문·정책은 본 폴더에 중복하지 않고
`rules/`·`decisions/`로 link만.)

> **2026-05 정리**: screen_events drop · proxy_guideline archive · shareholder_meeting → notice+results
> 분리 · proxy_advise scope 10→1(specialized scope은 각 data tool 직접 호출).

## 카테고리별 통계

각 tool 페이지의 `domain:` 프론트매터가 근거다. **표를 손으로
세지 말 것** — `scripts/check_tool_catalog.py` 가 이 합과 런타임을 대조한다.

| 도메인 | tool 수 | 무엇이 다른가 |
|--------|---------|---------|
| data | 27 | **DART(일부 KIND·KRX·ECOS)를 직접 읽어** 값을 만든다. 회사 식별(`company`)도 여기 — list/corpCode 조회다. API 1~14회 병렬 |
| action | 16 | **공시 수집·판독을 연결해 판단·요약**한다. `shareholder_commitment`(약속↔이행 대조) · `screener`(전체시장 조회 + 유형별 상세) · `governance_screen`(지정 기업 공시 원문 + 호출 LLM 평가 + 검토 순서) |
| reference | 3 | **회사·DART 무관 · API 0회.** `evidence`(접수번호→뷰어 URL) · `law_lookup`(법령 원문) · `proxy_guideline`(OPM 의결권 정책 원문) |

> 260817 정리: 이 표가 합 21 로 굳어 런타임 26 과 5 만큼 어긋나 있었다. 분류명(Company/Meeting/
> Data/Evidence/Action)이 프론트매터 `domain:` 과 별개 어휘라 어느 쪽도 갱신되지 않았다.
> **어휘를 `domain:` 하나로 합치고**, 미기재였던 3개(`order_contracts`·`shareholder_meeting_notice`·
> `shareholder_meeting_results`)를 `data` 로 채웠다. `evidence` 는 `data` 로 선언돼 있었지만
> **API 0회 · DART 무관**이라 `law_lookup` 과 같은 `reference` 로 옮겼다 — 옛 표도 이미 그 둘을
> 한 칸에 묶어두고 있었으니, 선언 쪽이 표를 못 따라간 것이었다.

## 진단 필드

주요 data/action tool은 `data.timings_ms`를 노출한다. 공통 키는 `total`, `resolve_company`이고,
tool별로 `scope.summary`, `fetch_decisions`, `decision_details`, `load_report_document` 같은 stage 키가
추가된다. 최근 3개 회사 실측 기준 반복 병목은 `dividend.decision_details`,
`treasury_share.fetch_decisions`였다(감사 기록은 private — open-proxy-storage). `value_up`은 `classify_value_up_roles`, `role_backfill_search.dart`로 plan/status/result/meta 분리
비용을 노출한다.

## 데이터 소스 매트릭스

| tool | DART API | KIND | Naver | 정적 JSON |
|------|----------|------|-------|----------|
| company | ✅ corpCode/company/list | - | 🔧 보강 | - |
| screener | ✅ list.json 전체시장 필러(corp_code 無) + details=유형별 파서 재사용 | - | 🔧 카드 링크 | ✅ 일별 시세 저장분 시총(보관된 최신 거래일, DART 0콜) |
| governance_screen | ✅ 회사별 유형 필터 list + 선택·지정 원문 document, 원문 창 확장 재사용 | 원문 수집의 허용된 fallback만 | - | - |
| shareholder_meeting_notice | ✅ list/document | - | - | - |
| shareholder_meeting_results | ✅ list/document | 🔧 fallback | - | - |
| ownership_structure | ✅ 사업보고서/majorstock | ✅ changes scope | - | - |
| dividend_disclosure | ✅ alotMatter | - | - | - |
| financial_metrics | ✅ fnlttSinglAcnt + Indx + AcntAll + audit | - | - | - |
| treasury_share | ✅ DS005 5종 | - | - | - |
| value_up | ✅ list/document | ✅ 0184 fallback | - | - |
| corp_gov_report | ✅ list/원문 | - | - | - |
| director_board | ✅ exctvSttus+drctrAdtAllMendngSttus 2종+개인별 · 사업보고서 원문(출석률·각주 해소·보수 산정기준 VIII-2) · 개인별5억+ API 하이브리드 교차검증 | - | - | - |
| asset_holdings | ✅ fnlttSinglAcntAll(계정) + otrCprInvstmntSttus(타법인출자) + get_document(III.주석) + stockPrice/stockTotal(시가마크) | - | - | - |
| corporate_restructuring | ✅ DS005 4종 병렬 | - | - | - |
| dilutive_issuance | ✅ DS005 4종 병렬 | - | - | - |
| corporate_deals | ✅ list+키워드 | - | - | - |
| order_contracts | ✅ list(I001) 단일판매·공급계약 키워드 + 원문 파싱 | - | - | - |
| risk_events | ✅ list(I001+B001)+키워드 | - | - | - |
| provisional_earnings | ✅ list(I001 결산잠정치·I002 공정공시) + 원문 파싱 | - | - | - |
| business_details | ✅ get_document 1콜(II.사업의 내용 + 주석 부문정보) + list(A001~A003) | - | - | - |
| financial_notes | ✅ get_document(III.재무에 관한 사항 주석·재무상태표) | - | - | - |
| price_multiple_data | ✅ 재무 4EP + company.json + fnlttSinglAcntAll + stockTotqySttus + alotMatter (firm) | - | - | ✅ 일별 시세 저장분(최신값) · 주간 시세·시총 저장분(과거 곡선) · KRX 시세 · ECOS 환율 |
| trading_data | - | - | - | ✅ 주간 시세(firm 끝점·universe·최근 약 1년 quote 는 일별 시세)·시장/섹터 시총·기준가 조정·업종분류 저장분 (보관 창보다 이전 quote 만 KRX 라이브) |
| performance_analysis | - | - | - | ✅ 일별·주간 시세(보관본 포함)·기준가 사건 원장·KRX 공식 지수·ECOS 국고채 금리·업종분류 구간·배당 결정공시 저장분 (외부 호출 0) |
| forward_estimates_data | - | - | - | ✅ 컨센서스 스냅샷 저장분(벤더 원천, DART 아님) |
| dividend_data | - (전수 수집본·결정공시 집계 조회) | - | - | ✅ 배당 확정·분기 저장분(alotMatter 수집본) + 결정공시 집계 + 상장정보 + 업종분류 |
| director_news | - | - | ✅ 뉴스 검색 API 1콜 | ✅ 부정 키워드 사전 |
| proxy_guideline | - | - | - | ✅ 패키지 데이터 open-proxy-guideline.md (API 0콜) |
| proxy_contest | ✅ D/B/I + document | ✅ vote_math whitelist | - | - |
| evidence | - | - | - | - (문자열 가공) |
| law_lookup | - | - | - | ✅ legalize-kr 법령 corpus 10법(4법 + 260902 확장 지배구조법·상증세법·금융지주회사법·금산법·은행법·보험업법) + 40룰 bridge |
| shareholder_commitment | ✅ value_up+corp_gov_report+dividend_disclosure+treasury_share+financial_metrics+stockTotqySttus (전부 재사용) | - | - | - |

✅ = 1차 source / 🔧 = 보조

## 흡수된 archive 페이지 (정보 출처)

본 17 페이지가 흡수·대체한 archive/analysis/ 자료:
- `company-tool-검증-예시` → `company.md` / `shareholder_meeting-tool-검증-예시` → `notice`·`results`
- `ownership_structure`·`dividend_disclosure`·`proxy_contest`·`value_up`·`evidence` 검증예시 → 각 동명 tool
- `corporate_restructuring-design`·`dilutive_issuance-design` → 각 tool / `related_party_transaction-design`
  → `corporate_deals` / `corp_gov_report-design` → `corp_gov_report`
- `cash-shareholder-return`·`total-shareholder-return` → archive 유지(CSR/TSR scope 제거)
- `release_v2-action-tool-검증-초안` → `proxy_advise_before_meeting` / `KIND-주총결과` → `results` fallback 이력

## 변경 이력

- 2026-10-24: 10-23~24 병합분(#212~#218)을 카탈로그 행에 반영 — `financial_metrics`(감사의견 정확 일치), `forward_estimates_data`(종목 0개 유니버스), `ownership_structure`(과거 시점·최대주주 본인 행), `provisional_earnings`([기재정정] 표 절·열 읽기), `dividend_disclosure`(기본 연도·사업연도 귀속·종류주식), `dividend_data`(결정공시 사업연도 번호), `asset_holdings`(주석 조회 실패 표시), `proxy_contest`(최대주주 본인 행).
- 2026-10-23: 10-22~23 병합분을 카탈로그 행에 반영 — `trading_data`(공식 지수·금리·시세 순위표·업종 구성 우선주 제외), `performance_analysis`(지수 target·벤치마크 위험지표·겹친 기간), `dividend_data`(현재가 기준 수익률 스크린), `dividend_disclosure`(분기배당 귀속 분기), `screener`(배당 짝 묶기·작은 유니버스 상세 자동), `ownership_structure`(분모 출처), `business_details`(부문표 기간), `financial_metrics`(순이익>영업이익 설명 줄·단일 포괄손익계산서). `dividend_data` 의 결정공시 횟수 범위 문구는 도구 페이지와 맞춤.
- 2026-09-09: `governance_screen` 파일럿 추가(32개 도구, action 4개). 지정 기업 최대 30개사의 원문에 연결된 LLM 판독과 검토 순서, 누락 항목·부분 근거·사람 미검토 표시. 공개매수·행동주의·소송의 존재만으로 부정 판단하지 않으며 증분 조회와 예약 실행을 구분한다.
- 2026-09-04: **도구 목록 정본을 이 표 하나로** — `wiki_index.md` Tools 절·`guide/architecture.md` 도구표는 링크로 대체, 루트 README 표는 이 표의 분류를 따른다. 상단(사람용)/하단(개발자용) 경계에 「여기서 멈춰도 됩니다」 구분선.
- 2026-05-01: 초기 tool 페이지 일괄 작성 + financial_metrics 신규
- 2026-05-18: 현재 16 public tool 체계로 정리(구 tool 명칭 제거)
- 2026-05-20: 도구–공시 매핑 페이지 추가 (260902 storage 이관 — 매트릭스와 frontmatter `data_source` 로 대체)
- 2026-05-31: financial_metrics 56 지표 확장 · value_up 역할 분리
- 2026-06-20: 카탈로그를 사람용("무엇을 답하나")으로 재정리 + 개발 상세 분리
- 2026-07-13: **law_lookup 신규(21번째 tool)** — 정관↔법령 양방향 조회. legalize-kr 원문 corpus(당시 4법: 상법·자본시장법·공정거래법·외부감사법) + 40룰 bridge, 회사·DART 무관. Evidence 카테고리 1→2
- 2026-09-03: **옛 도구명 `dividend` 잔재 정리 + 카탈로그 검사 확장** — 260902 개명 뒤 도구 설명 `ref:`·`when:` 16곳과 wiki 5곳이 없는 이름 `dividend` 를 가리키고 있었다(읽는 쪽이 LLM 이라 그대로 호출한다). 전부 `dividend_disclosure` 로. `check_tool_catalog.py` 가 이제 `ref:` 토큰을 런타임과 대조하고, 은퇴한 이름(`usage_tracker.TOOL_ALIASES` 키)이 설명에 서 있으면 실패한다. 같은 날 `dividend_data` 의 부분 장애 경로(매칭 수·원장·이력열 질의 하나만 실패)를 「없다」·예외 대신 「모른다」로 렌더하도록 고침.
- 2026-09-02: **law_lookup 코퍼스 4법 → 10법** — 금융회사 지배구조법·상증세법·금융지주회사법·금산법·은행법·보험업법 추가(조문 2,734 → 3,949). 법 우선순위·제목 앵커로 옛 4법 질의 정확도 유지(harness recall@10 85%).
- 2026-07-15: **screener 신규(22번째 tool)** — 전체시장 공시 스크리너 / 아침 디제스트. scan(전체시장 list.json market-scan, 하루 4콜)+details(유형별 파서 재사용). 시총=krx_weekly(DART 0콜)
- 2026-07-15: **screener `domain: action` 재분류** — Screening 카테고리를 Action으로 흡수(2→3). upstream 파서 오케스트레이션 + 디제스트/루틴 구동(액션 산출물). 루틴 레시피 [docs/routines](../../docs/routines/screener-morning-digest.md) 연동
- 2026-07-18: **business_details 신규(23번째 tool)** — "II.사업의 내용" 6필드(segments+사업장·가동률·rnd·수주·고객). markdown-primary.
- 2026-07-19: **business_details 확장** — D-트랙 3필드(financial_ops·financial_soundness·investment_property, KSIC 게이트) + 014 정정폴백 + reit_prose + `period=latest` 기본(사업·반기·분기 최신).
- 2026-07-19: **provisional_earnings 신규(24번째 tool)** — 영업(잠정)실적(I002 공정공시) 분기 잠정 매출·영업익·순익+YoY. financial_metrics 확정치보다 먼저. markdown-primary(table_markdown) + best-effort headline. 자동차 판매대수·조선 수주 등 비재무형 커버. screener `detail_kind=earnings` 연동.
- 2026-07-20: **asset_holdings 신규(25번째 tool)** — 자산주·NAV 스크리닝(계정 티어 + 상장지분 시가마크 + 시총 대비 배수). business_details의 자산가치 opt-in 필드에서 분리. 2스콥(summary·detail). Data 12→13.
- 2026-07-21: **business_details 확장** — `bsns_year`+`reprt_code`(DART 표준 11011/11012/11013/11014)로 특정 과거 시점 1건 조회 추가(`period`는 최신 스냅샷 전용, 시계열은 분기마다 반복 호출). 절대월 하드코딩 없이 `report_nm` 기수라벨 상대순서로 1/3분기 구분(비12월 결산법인 안전). [[260717_1220_decision_business-content-tool-roadmap]] 스코프 확장 참조.
- 2026-07-22: **getting_started 제거(26→25 tool, Discovery 카테고리 폐지)** — capability 질문은 MCPServer `instructions` 의 서버 오리엔테이션 + 각 tool desc 로 답한다(클라이언트 모델이 tool 목록을 직접 읽는다).
- 2026-07-23: **business_details 확장** — `raw_materials`(원재료 구성·매입 + 원재료 가격 추이)와 `product_pricing`(제품·서비스 가격·ASP·변동 원인) 추가. 전자는 두 소절을 독립 경계로 회수해 한 사업부의 기재 생략이 다른 유효 표를 덮지 않게 했고, 후자는 별도 가격 소절로 반환한다.
- 2026-08-03: **business_details·asset_holdings 응답 계약 확장** — 부재를 `absence_kind` 넷(`not_disclosed`·`cross_reference`·`narrative_only`·`extraction_failed`)으로 가르고 `absence_note` 에 근거를 싣는다. 값이 있을 때는 **원문 위치**(그 회사의 소절 제목 / 주석 원문 문구 인용)를 함께 낸다. `asset_holdings` 주석 4필드에 **연결/별도 기준**(`basis`)과 불일치 경고(`basis_conflict`) 추가 — 문서가 셀마다 선언한 XBRL 컨텍스트를 읽고, 선언이 없으면 기준을 내지 않는다.
- 2026-08-06: `wiki/tools/` 전반의 과정 서사를 현재형 설계 근거로 정리하고 회고는 private storage 로(경계 규칙 [[wiki_schema]] 0.0).
