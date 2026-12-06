---
type: tool
title: value_up
domain: data
scope: [summary, plan, commitments, timeline, tracker, low_pbr_list, high_dividend_list, attachment, ir_materials]
data_source: [DART OpenAPI list.json (I) + document.xml (밸류업 본문 + 키워드 매칭), KIND HTML (기업가치 제고 계획 0184 fallback 및 저PBR·고배당기업 공식 명단), treasury_share (cross-ref)]
related_disclosures: [기업가치제고계획, 자기주식취득결정, 자기주식소각결정, 자기주식의무소각-2026신법]
related_concepts: [주주환원, 배당성향]
related_decisions: [DART-KIND-매핑-화이트리스트-2026-04]

created: 2026-05-01
updated: 2026-12-07
---

# value_up

## 한 줄 요약
기업가치제고계획(밸류업) 공시 + 핵심 commitment 문장. 주주환원 정책·미래 약속 탭. 자사주 소각 이행 교차참조 포함.

## IR 발표자료

“삼성전자 IR 자료 줘”에는 최신 발표자료의 **원본 PDF 열기** 링크를 바로 제공한다. 목록 조회는 PDF를 다운로드하지 않는다.

“그 분기 반도체 영업이익은 얼마야?”에는 같은 자료번호로 `ir_read="index"`를 지정해 쪽별 텍스트 미리보기를 조회하고, 해당 `page`를 읽는다. 분기·부문·단위를 대조해 금액과 원본 해당 쪽 링크를 함께 답한다. `auto`는 텍스트를 먼저 읽고, 스캔이나 분리된 숫자 열처럼 판독에 문제가 있을 때만 이미지를 보낸다. 행·열의 대응이 모호한데 이미지가 없으면 같은 쪽을 `table_image`로 확인한다.

- `ir_source`는 `auto`, `kind`, `official` 중 하나. 거래소는 종목별 IR자료실, 공식 사이트 PDF 탐색은 카카오·삼성전자·삼성물산·NAVER·현대자동차·LG전자를 지원한다. 확인한 PDF가 없으면 회사별 공시 검색 결과에서 확인한 IR 게재처 링크를 제공할 수 있다.
- `start_date`와 `end_date`는 행사일 범위다. 분기만 지정하면 거래소에서 분기말 이후 120일 동안 열린 행사를 찾는다. 분기를 표기하지 않은 자료는 표지 확인 후보로 돌려준다. 회사 공식 자료실에서 행사일을 확인할 수 없는 파일은 행사일 범위 검색에서 제외한다.

## 거래소 공식 명단

상속·증여 주식평가와 예외를 물으면 [주가누르기방지법 사전 점검](screener.md#주가누르기방지법-사전-점검)을 연다. 거래소 등재 여부는 독립 조건으로 조회한다.

- “거래소가 공표한 저PBR 기업 알려줘.” → `scope="low_pbr_list"`. 회사별 공표일과 PBR 기준일, PBR, GICS 업종, 결산월을 함께 읽는다. `year`와 날짜 범위는 공표일 기준이다. [KIND 저PBR기업](https://kind.krx.co.kr/valueup/lowpbr.do?method=valueupLowpbrMain)
- “분리과세 고배당기업 명단에 하이트진로 있어?” → `scope="high_dividend_list", company="000080"`. 최근 기업가치 제고 계획 공시의 ‘해당’ 표시와 근거 공시, 최근 종료 사업연도, 배당성향과 이익배당금 증가율을 읽는다. KIND의 사업연도와 고배당기업 해당 연도는 다를 수 있다. [KIND 고배당기업](https://kind.krx.co.kr/valueup/dividend.do?method=valueupHighDividendMain)

회사명을 생략하면 전체 명단을 조회한다. `company`에는 KIND 표시 회사명 또는 종목코드를 입력한다. `market`으로 코스피·코스닥을 선택하고, `page`와 `page_size`로 나눠 받는다. JSON의 `matched_rows`는 조건에 맞는 원본 행 수이고 `next_page`는 다음 쪽 번호다.

“카카오 IR 자료랑 밸류업 자료 줘”라고 하면 실적발표 PDF와 최신 밸류업 본계획의 첨부 PDF를 함께 찾는다. 본계획에 첨부가 여러 개면 계획서 이름이 붙은 파일을 먼저 표시한다. 각 링크 옆의 접수번호와 PDF 번호로 같은 파일의 특정 쪽을 열 수 있다.

“삼성증권 고배당 공시의 첨부 계획서에서 주주환원 목표를 확인해 줘.” 명단의 `kind_acptno`로 `scope="attachment"`를 호출하면 첨부 목록에서 선택한 PDF의 원본 한 쪽과 전체 쪽수, 해당 쪽 링크를 받는다. `page`와 `pdf_index`는 1부터 센다. 텍스트층이 있으면 본문도 함께 제공하며, 이미지로 만든 도표는 반환된 쪽에서 직접 읽을 수 있다.

## 사용법
```
value_up(
    company="KB금융",
    scope="commitments",
)
```

자연어 예시:
- "KB금융 밸류업 commitment + 자사주 이행" → `scope="commitments"`
- "목표 ROE·배당성향 제시했어?" → `scope="commitments"` (`numeric_targets` 목표↔실적 대조표)
- "자사주 소각 계획 있어?" → `scope="commitments"` (`highlights` 비수치 약속 + `treasury_cross_ref` 이행)
- "하나금융지주 밸류업 본문 발췌" → `scope="plan"`
- "메리츠금융지주 밸류업 공시 timeline" → `scope="timeline"`

이행 추적 화면의 `funding.policies`는 기간·항목별 공시 목표와 산식, 연간 실적/추정치의 기준일, 결의·집행 출처, 결의 반영 후 잔여를 담는다. 결산월로 귀속 기간을 맞춘다. 배당 지급예정일만으로 집행을 판정하지 않는다. 공시로 확인한 과거 기간 합계가 있으면 겹치는 개별 금액을 대체한다. 미확인 입력·조건은 산출 보류 사유를 돌려준다.

다년 정책의 `progress.waterfall`은 재원에서 확인된 사업연도별 집행·미집행 결의를 차감한다. `basis`는 전체 정책 재원(`policy`), 회사 전망 범위의 중간값(`issuer_outlook`), 확인한 연도 입력만으로 산출한 부분 재원(`known_inputs`), 재원 없이 확인액만 누계한 경우(`activity_only`)를 구분한다. 워터폴에 쓰인 재원이 회사 전망이거나 계산에 컨센서스가 들어가면 `estimated=true`이며 첫 막대는 ‘추정 재원’, 마지막은 ‘추정 잔액’이다. 일부 연도의 실적만 사용하면 ‘실적 기준 재원·잔액’으로 표시한다. 잔액은 집행액과 미집행 결의액을 차감한 값이다. 여러 해에 걸친 공시 실적은 원래 기간으로 묶고, 기준을 초과한 금액도 보존한다.

이행 화면에는 정책기간 환원재원 워터폴과 연도별 이행 현황을 함께 표시한다. 조회 기준일 이내 회사 전망에서 적용 기간과 과거 집행분을 명시한 경우, 예상 정책총액 범위와 근거일을 표시한다. 워터폴과 누적 달성률은 범위 중간값 기준이고 결의 포함률에는 미집행 결의도 포함된다. 배분 이력, 주당배당금, 공시 원문과 산출 근거는 아래에서 한 번에 펼친다.

`progress.annual`은 회사 연간 기준(`disclosed`)과 누적 정책의 연도별 비교 기준(`modeled`)을 함께 제공한다. 산식형은 연간 실적·컨센서스에 정책 비율을 곱하고, 다년 정액형은 회사가 제시한 연간 기준액을 먼저 차감한 뒤 나머지를 목표가 없는 연도에 균등 배분한다. 연도별 실적은 귀속을 확인한 개별 거래로도 산출한다. 누적 워터폴에서 기간 합계를 쓴 경우 그 안의 개별 거래는 추가 차감하지 않는다. 각 기준액에 대한 집행 확인률과 결의 포함률을 구분한다. 분모가 0 이하이거나 분자 근거가 없으면 비율은 null이다.

단년·다년 정책의 `progress.annual[].quarters`는 사업연도의 각 분기별 집행 확인액(`executed`), 집행 증빙을 기다리는 결의액(`approved`), 근거 공시(`sources`)를 담는다. 배당은 배당기준일과 회사 결산월로 귀속 분기를 정하고 결산배당은 4분기에 둔다. 자사주는 최초 결의가 속한 회계분기에 귀속한다. 따라서 막대는 조회일 현재 각 귀속분의 이행 상태다. 연간·복수 연도 합계만 있는 금액은 분기에 배분하지 않는다. 분기별 그래프에서 연초 누적은 같은 사업연도에서 확인된 금액만 더하고 분기 자료가 없는 칸은 비워 둔다. 해당 분기와 연초 누적 모두 같은 연간 기준액으로 나눈다. 정책기간 누적을 선택하면 분모를 전체 정책의 재원으로 고정한다. 복수 연도 합산 공시는 마지막 귀속 연도에서 개별 거래를 대체하며, 분모 미확인 또는 미래 미관측 연도에는 비율을 표시하지 않는다.

`funding.distribution`은 회사 분배 기준, 공시된 과거 배분과 연도별 확인 거래, 주당배당금 전망을 제공한다. 과거 배분을 이용한 시나리오는 같은 과거 기간의 두 금액을 확인할 수 있을 때만 표시한다. 도구 재호출이 가능한 앱은 보이는 동안 10분마다 갱신하며 지정한 회사·기간을 유지한다.

## 입력 인자
| 인자 | 타입 | 필수 | 설명 | 기본값 |
|---|---|---|---|---|
| company | str | yes | 회사명 / ticker / corp_code | - |
| scope | str | no | 조회 종류 (아래 참조) | "summary" |
| year | int | no | 사업연도 | 0 |
| quarter | int | no | IR 실적 대상 분기. 1~4, 연도와 함께 사용 | 0 |
| ir_source | str | no | IR 자료 출처 auto / kind / official | auto |
| ir_read | str | no | IR 쪽 판독. auto, index(지정 쪽부터 최대 32쪽 미리보기), table_image(표 판독 재확인) | "auto" |
| document_id | str | no | 같은 조건의 IR 목록에서 선택한 발표자료 번호 | "" |
| page | int | no | 선택한 IR 또는 KIND 첨부 PDF의 원본 쪽 번호 | 1 |
| start_date / end_date | str | no | YYYYMMDD | "" |
| format | str | no | "md" / "json" / "app"(이행 추적 화면) | "md" |

scope:
- `summary`: 최신 공시 + 카테고리 분류 + treasury cross-ref (기본)
- `plan`: 원본 계획 본문 발췌 (1800자 제한)
- `commitments`: 핵심 약속 문장 + 24개월 자사주 이행 교차참조
- `timeline`: 공시 이력
- `tracker`: 회사가 공시한 목표·실적·전망을 공시일 순서로 조회한다. 예고·계획·이행현황·정정과 본문에서 밸류업을 언급한 공정공시를 포함한다. 기본 조회 기간은 약 3년이며 기간을 지정할 수 있다. 공시일, 지표 대상기간, 다음 발표 예정은 따로 표시한다. 앱의 지표 선택기로 한 지표의 이력을 모아 볼 수 있다.
- 이행 추적 화면과 지표 목록은 주주환원, 실적, 환원재원, 자본구조, 투자 순으로 회사가 언급한 항목을 보여준다. 첫 그룹에서 그래프나 수치 근거가 있는 지표를 먼저 선택한다. 잉여현금흐름은 환원재원, 순현금은 자본구조로 본다. 나머지 회사 고유 수치도 기타 정량지표에서 조회할 수 있다.
- 지배구조·주주 소통·사업 개편 등 정성적 약속과 후속 언급은 공시 날짜순으로 원문과 첨부 쪽수를 제공한다. 문구만으로 달성률이나 완료 여부를 계산하지 않는다.
- 목표 수치와 대상 기간이 확인되면 해당 지표의 실적과 목표를 기간별 세로 막대로 보여준다. 가로축은 대상 기간, 세로축은 공시 수치이며 목표는 점선 테두리로 표시한다. 목표 범위는 양 끝값 사이에 표시하고, 같은 기준으로 여러 기간의 실적이 있으면 실적 추이도 표시한다. 금액과 주식 수, 단년과 다년 평균, 공시에 명시된 연결·별도 기준은 나누어 그린다. 지표명이 표시된 표와 명시적인 이름·값 형식에서는 회사 고유 지표도 읽는다. 차트의 각 수치에서 공시 원문을 열 수 있다.
- 본문과 첨부 원문을 구분한다. 원본 판독기가 등록되면 PDF는 쪽별 근거를 제공한다. 미독·일부 판독·불명확한 수치는 원문 확인으로 남긴다. 확인한 공시별 근거는 조회 당시의 자료이며 달성률을 추정하지 않는다.
- `value_up(company="한화", scope="tracker", year=2026)`. 구조화된 응답은 `format="json"`. 공식 계획 최대 12건과 공정공시 후보 최대 8건을 최신순으로 확인하며, 누락 후보 수는 `coverage`에 표시한다.

## 출력 schema (data dict)
```json
{
  "company_id": "...",
  "availability_status": "...",
  "latest": {"disclosure_date": "...", "report_name": "...",
             "category": "pre_announcement|plan|progress|meta_amendment",
             "plan_title": "...",
             "source_type": "dart_xml|kind_html",
             "rcept_no": "...", "acptno": "..."},
  "latest_plan": {"disclosure_date": "...", "category": "plan",
                  "plan_title": "...",
                  "rcept_no": "...", "note": "..."},
  "latest_status": {"disclosure_date": "...", "category": "progress",
                    "plan_title": "...",
                    "rcept_no": "...", "note": "..."},
  "latest_result": {"disclosure_date": "...", "category": "progress|meta_amendment",
                    "plan_title": "...",
                    "implementation_sections": [{"tag": "implementation_result", "text": "..."}]},
  "meta_amendment": {"disclosure_date": "...", "category": "meta_amendment",
                     "plan_title": "...", "note": "..."},
  "implementation_sections": [
    {"tag": "implementation_status", "label": "이행현황", "text": "..."},
    {"tag": "implementation_outlook", "label": "이행전망", "text": "..."},
    {"tag": "implementation_result", "label": "이행결과", "text": "..."},
    {"tag": "future_plan", "label": "향후계획", "text": "..."}
  ],
  "embedded_results": [
    {"tag": "implementation_result", "text": "고배당기업 재공시 안에 업데이트된 이행결과..."}
  ],
  "items": [...],
  "highlights": [...],
  "latest_excerpt": "...",
  "treasury_cross_ref": {"cancelation_decision_count_24m": N,
                         "acquisition_count_24m": N,
                         "acquisition_for_cancelation_count_24m": N,
                         "acquisition_for_cancelation_amount_krw_24m": ...,
                         "trust_contract_count_24m": N},
  "search_diagnostics": {...},
  "no_filing": false,
  "filing_count": N,
  "usage": {"dart_api_calls": N, "mcp_tool_calls": 1}
}
```

핵심 필드:
- 공시 카테고리 자동 분류:
  - `pre_announcement`: 계획 수립/공시 예정 안내
  - `plan`: 원본 계획 또는 개정 계획
  - `progress`: 이행현황
  - `meta_amendment`: 고배당기업 형식 재공시 (실계획은 원본에 있음)
- 최신이 `meta_amendment`면 실계획 본문을 `latest_plan`으로 별도 노출.
- `latest_plan`: 가장 최신 본계획/개정계획. "무엇을 하겠다는 계획인지" 확인하는 기준 문서.
- `latest_status`: 가장 최신 이행현황/이행내역. "지금 어디까지 했는지" 확인하는 기준 문서. 없으면 `null`.
- `latest_result`: 명시적 `이행결과`가 발견될 때만 별도 노출. 없으면 `null`.
- `meta_amendment`: 고배당기업 표시 등 형식 재공시. 본계획이나 최신 이행현황을 대체하지 않는다.
- `plan_title`: 본문 `1. 계획서 명칭` 값. `report_nm`보다 문서 성격을 더 잘 드러내는 경우가 있어 category 보정에 사용한다.
- `implementation_sections`: `2. 주요 내용` 내부의 이행현황/이행내역/이행전망/이행결과/향후계획 태그.
- `embedded_results`: 고배당기업 재공시처럼 meta 공시 안에 업데이트된 이행결과/현황이 들어 있는 경우 별도 노출.
- `treasury_cross_ref`: 24개월 내 자사주 소각/취득/신탁 카운트 (commitment 이행 검증)

## Data sources
- **DART API**: `list.json` (pblntf_ty=I) + 키워드 "기업가치 제고" → 없으면 KIND `기업가치 제고 계획(0184)` 재시도
- **KIND**: 밸류업 카테고리 추가 source
- **treasury_share**: 24개월 cross-ref (별도 호출)
- IR 조회는 회사 식별 후 출처별 목록을 한 번씩 조회한다. 파일 선택 시 PDF 한 건을 열고, 목록과 원본은 짧게 캐시한다. 표지의 기간 불일치·복수 기간·판독 불가를 쪽 응답에 표시한다. 발표 PDF를 확보하지 못하면 회사별 공시를 추가 확인할 수 있다.
- 기존 요약·계획·약속 조회의 외부 호출은 일반 5회, 최대 6회. commitments scope는 latest/plan/status/result 4건 + 자사주 교차참조

이행 추적은 회사별로 I001·I002 목록을 검색한 뒤 후보 본문과 첨부를 읽는다. 공시 수와 첨부 형태에 따라 호출 횟수가 달라진다. 본문 조회 시간 한도에 도달하면 확인한 공시와 남은 후보 건수를 반환한다.

## Flow

```mermaid
sequenceDiagram
    participant U as User
    participant T as value_up
    participant R as resolve_company_query
    participant DL as DART list.json (I)
    participant DX as DART document.xml
    participant K as KIND 0184 (밸류업 카테고리)
    participant TS as treasury_share API
    U->>T: company="KB금융", scope="commitments"
    T->>R: company_query → corp_code
    T->>DL: list.json (pblntf_ty=I, "기업가치 제고" keyword, requested window)
    DL-->>T: items (밸류업 공시 후보)
    alt items 0건
        T->>K: KIND 0184 카테고리 검색 (fallback)
    end
    alt 둘 다 0건
        par 진단 검색 병렬 (2-year window)
            T->>DL: DART 진단 (target_year-2 ~ target_year)
        and
            T->>K: KIND 진단 (같은 window)
        end
    end
    loop plan/status/meta 판별에 필요한 후보 본문
        T->>DX: document.xml (계획서 명칭 + 주요 내용 태깅)
    end
    T->>T: category 분류 (pre_announcement/plan/progress/meta_amendment)
    T->>T: latest_plan + latest_status + nullable latest_result 구성
    opt scope in {summary, commitments}
        T->>TS: treasury_share (24개월 acquire/cancelation cross-ref)
    end
    T-->>U: ToolEnvelope (latest + highlights + treasury_cross_ref)
```

호출 횟수: 기본 DART list + 최신 본문. plan/status가 별도 공시면 필요한 후보 본문을 추가 조회한다.
`latest_result`는 별도 검색을 강제하지 않고, 이미 읽은 status/meta 본문 안에서 명시적 `이행결과`가 발견될 때만 채운다.
요청 구간에 고배당 재공시 등 meta만 있어 plan/status가 비면, 명시적 start/end 요청이 아닌 한
최근 2년 role backfill 검색으로 본계획과 최신 이행현황을 보강한다.
KIND fallback +1, 진단검색 +2, role backfill +1, treasury cross-ref +1.

## 파싱 전략
- DART 거래소 공시(I) 밸류업 키워드 검색.
- 카테고리 자동 분류:
  - `pre_announcement`: report_name에 "기업가치제고계획예고" 포함
  - `meta_amendment`: report_name에 "고배당기업"/"고배당법인" 포함 (조세특례제한법 형식 재공시)
  - `progress`: report_name 또는 본문 `계획서 명칭`에 실제 관측된 progress 표현 포함
    (`이행현황`, `이행 현황`, `이행결과`, `진행 현황`)
  - `plan`: 그 외
- `계획서 명칭` 우선 단서: KT&G처럼 report_name은 일반 `기업가치제고계획(자율공시)`이나 본문 명칭이 `2025년 KT&G 기업가치 제고계획 이행현황`인 경우 `progress`로 본다.
- **`pre_announcement` 은 `plan_title` 이 비는 게 정상이다** — 예고공시는 「계획을 언제 내겠다」는 안내라
  계획 본문이 없다. 빈 `plan_title` 을 누락으로 세면 안 된다.
- `주요 내용` 태깅:
  - `implementation_status`: 실제 관측된 현황/내역 표현
    (`이행현황`, `이행 현황`, `이행내역`, `이행 내역`, `진행 현황`), 실적 비교, 전년 대비 개선 등.
  - `implementation_outlook`: 이행전망, 예상, 추진/예정 수치.
  - `implementation_result`: 명시적 `이행결과`.
  - `future_plan`: 배분원칙 upgrade, 중장기 계획.
  - `meta_reference`: 고배당기업 표시, 기존 공시 참조, 재공시 안내.
- 사용자에게 기업가치제고계획을 설명할 때의 기본 패키지는 `latest_plan` + `latest_status`다.
  Plain language: `latest_plan`은 "무엇을 하겠다는 계획", `latest_status`는 "지금 어디까지 했는지"다.
- `latest_result`는 억지로 찾는 필드가 아니라, status/meta 본문에서 명시적 `이행결과`가 발견되면 따로 올리는 nullable 필드다.
- `meta_amendment`는 최신 공시일 수 있어도 `latest_status` 대체물로 쓰지 않는다.
  - progress와 거의 동일하면 중복 본문을 반복하지 않고 고배당기업 표시/재공시 사실만 표시한다.
  - meta 안에 `implementation_result`가 있으면 `embedded_results`로 progress 옆에 병합 노출한다.
- **목표 ↔ 실적 대조의 ROE (261021, DATA-FY3)**: 반기·분기 결산 회사(리츠)는 `financial_metrics` 요약의 `period_months` 가 12 가 아니고 `roe_pct` 가 한 결산기(6·3개월) 값이다.
  이때 ROE 목표는 `roe_12m_pct`(12개월 결산기 합 ÷ 평균 지배자본)로 판정하고 행에 `actual_field:"roe_12m_pct"`·기준 문구를 붙인다(롯데리츠 FY2025: 1.70% → 3.13%).
  12개월 값을 못 만들면 한 결산기 값으로 판정하지 않고 「대조 못 함」 + 까닭(한 결산기 값 병기)이다. ROA·ROIC 는 값 그대로이고 「한 결산기 N개월 기준(연환산 아님)」 주의가 붙는다.
  `actual_basis` 의 사업연도는 그 보고서의 실제 기간(`2025-07-01~2025-12-31 · 6개월 결산기`)이다. 12개월 결산 회사는 응답이 그대로다.
- `_COMMITMENT_KEYWORDS` 매칭 문장 추출 (highlights).
- summary/commitments scope에 24개월 자사주 이벤트 교차참조 (`treasury_cross_ref`).
- 알려진 한계:
  - 본문 텍스트 짧음 (PDF 첨부 중심) — viewer_url로 직접 확인 권장.
  - `_COMMITMENT_KEYWORDS` 매칭 0건이면 highlights 비어있음 (키워드 튜닝 여지).
- regression 0 검증: 200기업 audit `value_up.summary` 50.5% exact (99/196), no_filing 48.0% (94건, 미제출 정상).

## 관련 공시 (rules/disclosures/)
- [[기업가치제고계획]] — DART+KIND, 자율/수시, 본계획·이행점검
- [[자기주식취득결정]] — cross-ref (24개월 acquire 카운트)
- [[자기주식소각결정]] — cross-ref (24개월 retire 카운트)
- [[자기주식의무소각-2026신법]] — 1년 내 의무소각 (commitment 검증 trigger)

## 관련 개념 (rules/concepts/)
- [[주주환원]] — value_up은 정책·약속, dividend는 사실 (역할 분리)
- [[배당성향]] — 밸류업 commitment 핵심 지표

## 관련 결정 (decisions/)
- [[DART-KIND-매핑-화이트리스트-2026-04]] — KIND 밸류업 카테고리 0184 fallback
- cross-domain 체이닝(v1 설계문, 260831 삭제) — VUP → DIV (사실) / TRS (자사주 이행) 체이닝

## 관련 audit/fix (private storage `wiki-private/architecture/audits/`)
- 260429_0912_audit_parsing-200기업-v2-no_filing — value_up.summary 50.5% exact
- 계획서 명칭·주요 내용 이행 태그 전수 검증(KOSPI500 + KOSDAQ150) 기록: private storage

## 알려진 issue + TODO
- `_COMMITMENT_KEYWORDS` 튜닝 (LG에너지솔루션 등 매칭 0건 케이스).
- 재공시/기재정정 timeline 연결 케이스 → `requires_review`.
- KIND 제목 검증 실패 시 `requires_review`.
- ROE/PBR/배당성향 목표 자동 추출 (TODO, 현재는 highlights 문장만).

## 범위형 재원과 연결·별도 목표

- 정책 원문에 표시한 사업연도·환원율 범위를 보존한다. 연간 정책에는 적용 연도 전체와 개별 산정 연도가 함께 있다. 원화 재원과 잔여액은 하단과 상단별로 계산한다.
- 회사가 조정한 잉여현금흐름에 대한 실제 환원율을 공시하면, 같은 사업연도·회계 기준의 배당과 매입·소각을 합산해 보여 준다. 회사 예상치에는 예상 표시를 붙인다. 원화 기준 금액이 없으면 비율만 비교한다.
- 정기보고서는 접수번호로 고정한 원문에서 배당 절과 실제 지급·소각 근거를 읽는다. 읽은 근거는 접수번호별로 잠시 재사용하고 재원과 이행액은 조회 때 다시 계산한다.
- 같은 기간의 연결·별도 목표는 기준별로 나눈다. 원문·첨부·거래 내역의 조회 한도는 따로 적용하고 미확인 항목을 표시한다.

## 변경 이력
- 2026-11-30: 거래소와 공식 IR 자료실의 발표자료 검색 및 원본 쪽 열람을 추가했다.
- 2026-11-30: 사업연도·환원율 범위, 연결·별도 목표 비교와 단계별 조회 한도를 추가했다.
- 2026-11-29: 세로 막대그래프에 사업연도·분기와 금액·달성률 축 전환을 추가했다.
- 2026-11-29: 다년 정책의 재원 워터폴과 기준 선택형 사업연도별 이행률을 추가했다.
- 2026-10-21: 목표 대조(`numeric_targets`)의 ROE 를 반기·분기 결산 리츠에서는 12개월 값(`roe_12m_pct`)으로 판정 — 한 결산기(6개월) ROE 를 연간 목표에 대던 것을 바로잡음(DATA-FY3). 위 「파싱 전략」.
- 2026-10-18: md 의 「(정상 NO_FILING)」 → 「(정상)」(상태값 이름을 문장에 쓰지 않는다).
- 2026-04-18: value_up tool 검증 + release_v2 go
- 2026-04-19: 4개 기업 (KB금융 / 하나금융지주 / LG에너지솔루션 / 메리츠금융지주) summary 통과
- 2026-04-29: 200기업 audit 50.5% exact (no_filing 48% 분리)
- 2026-05-01: tool wiki 페이지 작성

정기보고서에만 주주환원 방침이 있는 기업도 배당정책을 확인합니다. 공시에서 환원율의 분모와 기간을 확인하면 회사가 발표한 연간 실적을 목표와 대조합니다. 보통주 주당배당금 하한은 연간 실적과 원 단위로 비교하고, 컨센서스에는 ‘예상’을 표시합니다. 다년 재원의 일부만 계산되는 경우 같은 기간에 별도로 공시된 연간 금액 목표와 집행·결의 포함 달성률을 함께 표시합니다.

거래소 공표 명단을 채팅에서 펼치려면 `display_chart(query.kind="krx_low_pbr")`를 호출합니다.
