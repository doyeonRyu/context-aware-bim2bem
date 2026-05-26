---
description: shading_delta.json을 TTL ontology에 적재하고 OSM 변수로 직렬화 (Step 3)
---

openstudio-generator subagent에 다음을 요청하라.

작업:
1. `revit/shading_delta.json` 로드
2. TTL 노드 생성/갱신 (Brick + BOT + IBE + BEM 의미 그래프)
   - `ibe:ContextSurface`, `ibe:GeometricProfile`, `ibe:MaterialOpticalProfile`
   - 창/문 개구부 → `ibe:OpeningElement`
   - 광학 4종 변수 (`solar_reflectance`, `visible_reflectance`, `thermal_absorptance`, `transmittance`) 모두 `MaterialOpticalProfile`에 매핑
   - `bem:ShadingMapping`, `bem:ShadingConstruction`, (transmittance>0 시) `bem:TransmittanceSchedule`
3. 관계 연결
   - `bot:Site -> ibe:hasContextElement -> ibe:ContextSurface`
   - `ibe:ContextSurface -> ibe:hasGeometry / ibe:hasOpticalProfile`
   - `bem:OpenStudioModel -> bem:hasShadingMapping -> bem:ShadingMapping`
4. 기본값 규칙 적용 (Concrete → 불투명 콘크리트 프리셋, transmittance 미지정 → 0.0)
5. (material × optical) 시그니처 단위로 dedup
6. TTL 저장: `results/testbuilding_brick_extension.ttl` + 복사본 `ontology/testbuilding_brick_extension.ttl`
7. TTL 기반 OSM 변수 JSON 직렬화: `results/openstudio_shading_variables.json`

원칙: TTL을 single source of truth로 운용. JSON에서 OSM으로 직접 가지 말 것.

현 구현은 `generate_shading_ontology_and_openstudio.py`를 호출.

완료 후 다음 단계가 `/inject-osm`임을 안내.
