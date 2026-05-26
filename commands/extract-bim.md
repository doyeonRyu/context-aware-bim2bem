---
description: Revit에서 현재 선택된 객체를 contexts_delta.json으로 추출 + 광학 변수 보강 (Step 2)
---

context-json-exporter subagent에 다음을 요청하라.

목적: Revit에서 사용자가 선택한 객체를 그대로 `revit/contexts_delta.json`으로 직렬화한다. 자연어 시나리오를 Revit에 새로 추가하는 단계는 없고, raw → delta 변환 단계도 없다. C# 스크립트가 곧바로 delta 스키마(2.0)로 디스크에 기록한다.

작업:
1. **선택 객체 확인** — `get_selected_elements`로 카테고리·이름·Id 미리 확인
2. **C# 추출 실행**
   - `code/extract_shading_via_mcp.cs`를 `Read`로 불러와
   - `send_code_to_revit(code=<읽은 본문>)` 호출
   - 결과: `revit/contexts_delta.json` (schema_version=2.0) 직접 생성
   - 첫 호출이 2분 안에 안 끝나면 짧은 ping 한 번 보내고 재시도
3. **null 광학 변수 보강 (Claude)**
   - 위 파일을 읽어 `optical_properties.solar_reflectance` 또는 `visible_reflectance`가 null인 객체 식별
   - 각 고유 `material_name`에 대해, 다음 입력으로 두 값을 추정:
     - `material_name` (예: Brick, Glass, Concrete, Cast In Situ)
     - `color_rgb` (RGB → 휘도 L)
     - `transmits_light` 플래그 + `transmittance`
   - 결정론적 베이스라인: `python code/infer_optical_from_shading.py revit/contexts_delta.json`
   - Claude가 추가 판단으로 값을 보정해도 됨 (재질 특성·문헌 통상값)
   - 갱신 시 각 객체의 `optical_properties.inferred_fields`, `inference_rationale`, `source = "revit_partial + llm_inferred"` 기록
4. **터미널 알림** — 추정한 재질별로 다음 형식 출력:
   ```
   [추정] material='<name>' RGB=[r,g,b] transmits_light=<bool>
      solar_reflectance   = <value>
      visible_reflectance = <value>
      근거: <one-line rationale>
   ```

스키마(2.0) 필수 필드:
- top: `schema_version`, `extracted_from`, `coordinate_system`, `shading_objects[]`, `next_step`
- per object: `element_id`, `stable_id`, `category`, `type_name`, `level`,
  `material_name`, `color_rgb`,
  `optical_properties{solar_reflectance, visible_reflectance, thermal_absorptance, transmittance, transmits_light, source, inferred_fields, inference_rationale?}`,
  `materials[]` (원본 풀세트), `geometry{...}`

완료 후 다음 단계가 `/build-knowledge`임을 안내.
