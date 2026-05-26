---
description: 통합 TTL에 SPARQL 질의 → 검증(Q1/Q2/Q3) 또는 retrofit 추천(P1/P2/P3) (Step 6)
argument-hint: <자연어 질의>
---

analysis-agent subagent에 다음을 요청하라.

자연어 질의:
$ARGUMENTS

작업:
0. 질의 의도를 두 모드 중 하나로 분기
   - **검증 모드** — 다음 키워드 포함 시: `검증`, `verify`, `verification`, `Q1`, `Q2`, `Q3`, `동작 점검`, `sparql 동작`, `질의 가능`, `적재 확인`
     - 실행: `python3 code/query_retrofit_context.py --mode verification`
     - 출력: `results/sparql_verification.md`
     - Q1: 차폐 객체별 재료·광학 4변수 조회 (도시 맥락 적재)
     - Q2: 시나리오별 연간 facility 부하 비교 (시뮬 결과 머지)
     - Q3: RevitElement ↔ ShadingSurface stableId 조인 (BIM 매핑 무결성)
     - 결과 보고: 각 질의 응답 행 수와 핵심 인사이트 1–2줄 요약
   - **추천 모드** (기본) — 검증 키워드가 없을 때 아래 1–5 단계로 진행

1. 질의를 미리 정의된 패턴(P1/P2/P3) 중 하나로 매칭
   - P1: 차폐 강도별 zone retrofit 우선순위
   - P2: 광학 속성 기반 EEM 후보
   - P3: Decision Shift diff (context 전후 비교)
   - 매칭 불가 시 사용자에게 패턴 선택 또는 자유 질의 여부 확인
2. `query_retrofit_context.py --mode recommendation`로 SPARQL 실행 (rdflib)
3. 결과를 LLM grounding 블록으로 변환 — TTL에 없는 사실은 만들지 말 것
4. grounding 위에 추천 자연어 작성 (우선순위, 절감량 추정, 근거)
5. `results/retrofit_recommendation.md`에 timestamp 포함해 append 또는 신규 저장

전제 조건:
- TTL에 시뮬 결과가 머지되어 있어야 함. 미머지 시 `/simulate` 선행 안내.
