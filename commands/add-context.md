---
description: 자연어 시나리오를 Revit-MCP로 BIM에 반영 (Step 1)
argument-hint: <자연어 컨텍스트 시나리오>
---

bim-generator subagent에 다음 자연어 시나리오를 전달해 Revit BIM에 주변 컨텍스트 객체를 생성하도록 요청하라.

시나리오:
$ARGUMENTS

요구 사항:
- grid·축·치수·재질이 명시되어 있는지 검증, 모호하면 사용자에게 재요청
- 생성 결과(추가된 객체의 stable_id 목록)를 `bim_generation_log.json`에 기록
- 완료 후 다음 단계가 `/extract-bim`임을 안내
