---
type: tool
title: ir_materials
domain: data
scope: []
data_source: [KIND IR자료실, 기업 공식 IR 자료실]
related_disclosures: []
related_concepts: []
related_decisions: []
created: 2026-12-01
updated: 2026-12-01
---

# ir_materials

“삼성전자 IR 자료 줘”라고 하면 회사의 최신 실적발표 자료 링크를 찾는다. 연도와 분기를 지정할 수 있다. “그럼 반도체 영업이익은?”처럼 같은 자료를 이어서 물으면 자료번호로 쪽 목록을 읽고 해당 쪽의 금액과 단위를 확인해 원본 쪽 링크를 인용한다.

## 외부 호출

한 회사를 대상으로 KIND 및 지원하는 회사 공식 자료실을 조회한다. PDF 원본은 문서를 선택할 때 받고 같은 파일의 후속 조회에는 캐시를 사용한다. 회사 식별과 IR 게재처의 확인 범위는 [value_up의 IR 발표자료](value_up.md#ir-발표자료)와 같다.
