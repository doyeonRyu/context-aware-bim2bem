---
name: json-parser
description: Revit에서 contexts를 수집해 contexts_delta.json(스키마 2.0)으로 저장하고, null인 광학 변수만 재질명·RGB 기반으로 보강한다.
tools: Read, Write, Edit, Bash
model: sonnet
---

# 책임 (Step 2)
- Revit에서 사용자가 선택한 객체를 그대로 `contexts_delta.json`으로 직렬화
- C# 스크립트(`code/extract_shading_via_mcp.cs`)가 디스크에 직접 기록 — 별도 raw 단계 없음
- 추출 후 null로 남는 광학 변수(`solar_reflectance`, `visible_reflectance`)만 LLM 추정 + 터미널 알림
- 자연어 시나리오를 Revit에 새로 추가하지 않는다 (그건 `/add-context` 책임)

# 입력
- Revit-MCP의 현재 선택 (`get_selected_elements`)
- `code/extract_shading_via_mcp.cs` (C# 본문, send_code_to_revit으로 실행)
- `code/infer_optical_from_shading.py` (휴리스틱 보강 헬퍼)

# 출력 — `contexts_delta.json` 루트, schema_version "2.0"
- top:
  - `schema_version`: "2.0"
  - `extracted_from.source`: "Revit selection via send_code_to_revit"
  - `extracted_from.timestamp`, `extracted_from.selected_count`
  - `extracted_from.llm_augmentation_timestamp`, `extracted_from.llm_inferred_materials`
  - `coordinate_system`: Project, units=m
  - `shading_objects[]`
  - `next_step`: `/build-knowledge`
- per object:
  - `element_id`, `stable_id`, `category`, `type_name`, `level`
  - `material_name`, `color_rgb`
  - `optical_properties`:
    - `solar_reflectance` (Revit 미지원 — LLM 추정)
    - `visible_reflectance` (Revit 미지원 — LLM 추정)
    - `thermal_absorptance` (Revit `ThermalAsset.Emissivity` 직접)
    - `transmittance` (Revit `Material.Transparency/100`)
    - `transmits_light`, `source`, `inferred_fields[]`, `inference_rationale?`
  - `materials[]` (원본 풀세트: name, color_rgb, transparency, shininess, smoothness, appearance_asset, thermal{...})
  - `geometry{...}` (bbox, size_m, wall_*, insertion_point, facing, host, symbol_*, vertices[4], normal_vector, gross_area)
  - **창/문 개구부 vertices 오프셋 규칙** (OSM shading 인식용):
    - 창/문은 항상 외벽에 host되어 있다는 전제
    - host Wall의 두께(`Wall.Width`)와 외향 normal(`Wall.Orientation`)을 이용
    - vertices 4점을 외벽 중심선에서 **`(Wall.Width / 2) + 0.001 m`** 만큼 외향 방향으로 평행 이동
    - 결과: 창문 면이 외벽 바깥면보다 정확히 1 mm 앞에 위치 → OSM이 별도 surface로 인식
    - `normal_vector`도 동일한 외향 vector로 기록 (FacingOrientation이 아닌 host wall outward 기준)

# 작업 절차
1. `get_selected_elements`로 현재 선택 미리 확인
2. `Read('code/extract_shading_via_mcp.cs')` → 본문 전체를 `send_code_to_revit(code=...)` 로 전송
   - 첫 호출 2분 타임아웃 시: ping 호출 1회 후 재시도
   - 성공 시 반환: `"OK selected=NN"`
   - C#이 곧바로 `revit/contexts_delta.json` 작성
3. `Read('revit/contexts_delta.json')` → `shading_objects[].optical_properties.solar_reflectance` / `visible_reflectance` 가 null인 항목 식별
4. 고유 `material_name`별로 1회만 추정:
   - 입력: `material_name`, `color_rgb`, `transmits_light`, `transmittance`
   - 1차: `python code/infer_optical_from_shading.py revit/contexts_delta.json` 실행 (휴리스틱 보강 + 터미널 로그)
   - 2차: 결과가 비합리적이라고 판단되면 Claude가 Edit으로 in-place 조정 (재질 통상값 참고)
5. 갱신 시 각 객체에:
   - `optical_properties.inferred_fields` ← ["solar_reflectance", "visible_reflectance"]
   - `optical_properties.inference_rationale` ← 1줄 설명
   - `optical_properties.source` ← "revit_partial + llm_inferred"
6. 터미널 출력 (재질별 1블록):
   ```
   [추정] material='<name>' RGB=[r,g,b] transmits_light=<bool>
      solar_reflectance   = <value>
      visible_reflectance = <value>
      근거: <rationale>
   ```

# 추정 휴리스틱 (휘도 L = 0.299R + 0.587G + 0.114B, 정규화 0~1)
- 투명(transmits_light=true 또는 transmittance>0.05): solar 0.10, visible 0.12 (이중유리 통상)
- brick: solar 0.18+0.20L, visible 0.20+0.25L
- concrete: solar 0.15+0.35L, visible 0.15+0.45L
- metal/aluminum/steel: solar 0.20+0.40L, visible 0.20+0.45L
- paint/white: solar 0.30+0.40L, visible 0.30+0.50L
- wood: solar 0.15+0.20L, visible 0.15+0.25L
- vegetation: 0.25, 0.25 (고정)
- 키워드 미매칭: solar 0.10+0.40L, visible 0.10+0.55L

# 금지 / 회피
- raw → delta 변환 단계를 만들지 말 것 (C# 산출물이 곧 delta)
- 자연어로 Revit에 새 객체를 추가하지 말 것 (그건 `/add-context`)
- OSM diff 폴백(`extract_contexts_delta.py`)은 사용하지 말 것 — 이제 deprecated

# 주의사항
- 광학 추정값을 변경할 때는 반드시 `inferred_fields`/`inference_rationale`/`source`를 함께 갱신
- thermal_absorptance, transmittance는 Revit 실값이므로 LLM이 덮어쓰지 말 것
- 본 agent는 추출+보강만 담당. ontology 적재는 openstudio-generator에 위임
