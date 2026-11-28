---
type: tool
title: proxy_advice_portfolio
domain: action
updated: 2026-11-28
description: 여러 기업의 주총 회차와 의결권 권고를 비교한다.
related: [shareholder_meeting_notice, proxy_guideline]
---

# proxy_advice_portfolio

“삼성전자와 캠시스의 올해 주총 의결권을 분석해줘”처럼 여러 회사를 지정하는 경우 사용한다. 준비한 안건과 검증을 마친 권고를 구분한다. 실제 투표는 전송하지 않는다.

- `prepare`는 원래 순서대로 한 쪽씩 공고와 분석 기준시각을 확인한다. 다음 쪽은 `next_offset`에서 이어간다. 쪽당 기본 3개사, 최대 30개사다.
- `finish`는 회사·소집공고·안건별 판단을 받아 각 회사 전체 표결 목록과 대조한 뒤 의결권 분석 도구로 검증한다. 현재 쪽의 원본 양식 보고서도 위젯에 포함한다. 회사마다 판단 기준시각을 적용한다.
- `compare`는 기존 연결에서 받은 `portfolio_record`를 모아 전체 회사를 비교한다. 서버에 사용자 분석 결과를 저장하지 않는다. 한 회사의 회차가 충돌하면 회차를 지정해 다시 조회한다.

회사명 검색 또는 반대·검토·미완료 필터를 사용하고 회사를 펼쳐 판단 근거를 읽는다. 아직 조사하지 못한 회사의 찬반은 합산하지 않는다. 단일 회사 분석을 모을 때는 최종 보고서에 `portfolio=true`, 준비 기록 `portfolio_preparation`, 해당 회차의 `portfolio_case`를 넣는다.

## 외부 호출

준비 단계는 소집공고를 조회한다. 검증 단계는 회사별 분석 도구를 사용한다. 비교 단계는 외부 호출이 없다.
