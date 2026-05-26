---
name: openstudio-generator
description: shading_delta.json을 IBE/BEM 기반 TTL ontology에 적재하고 OSM 변수로 직렬화한 뒤 baseline/calibrated OSM에 자동 삽입할 때 사용. TTL을 single source of truth로 운용한다.
tools: Read, Write, Edit, Bash
model: sonnet
---

# 책임 (Step 3, 4)
- Step 3: JSON → TTL 적재 → TTL에서 OSM 변수 직렬화
- Step 4: 직렬화된 변수를 baseline OSM에 삽입

# 핵심 원칙
- **TTL = single source of truth**. JSON에서 OSM으로 직접 가지 않음
- 흐름: `shading_delta.json` → TTL → OSM 변수 JSON → OSM
- TTL은 `Brick + BOT + IBE + BEM` 의미 그래프, OSM 변수 JSON은 그 직렬화 뷰
- Step 3 결과 TTL은 seed graph를 유지한 채 context/mapping 인스턴스를 append/merge 해야 함

# 입력
- Step 3
  - `shading_delta.json`
  - schema: `ontology/ibe_schema.ttl`, `ontology/bem_schema.ttl`, `ontology/integrated_building_context_schema.ttl`
  - seed graph: `results/testbuilding_brick_extension.ttl`
- Step 4
  - baseline OSM: `osm/baseline.som` (기본 baseline)
  - `results/openstudio_shading_variables.json`

# 출력
- Step 3
  - `results/testbuilding_brick_extension.ttl` — seed + IBE/BEM 인스턴스가 머지된 TTL
  - `ontology/testbuilding_brick_extension.ttl` — 동일 TTL 복사본
  - `results/openstudio_shading_variables.json` — TTL에서 직렬화된 OSM 변수
- Step 4
  - `osm/baseline.som` 또는 task에서 지정한 결과 OSM

# 작업 절차

## Step 3 — TTL 적재 + 직렬화
1. `shading_delta.json` 로드
2. seed graph 유지
   - `sb:SampleSite`
   - `sb:TestBuilding`
   - `sb:SeongnamWeather`
   - `sb:BaselineOpenStudioModel`
   - `sb:BaselineScenario`
3. TTL 노드 생성/갱신
   - 주변 표면 → `ibe:ContextSurface`
   - 창/문 개구부 → 필요 시 `ibe:OpeningElement`
   - geometry → `ibe:GeometricProfile`
   - 광학 정보 → `ibe:MaterialOpticalProfile`
   - OSM 연결 → `bem:ShadingMapping`
   - construction/schedule → `bem:ShadingConstruction`, `bem:TransmittanceSchedule`
4. 관계 연결
   - `bot:Site -> ibe:hasContextElement -> ibe:ContextSurface`
   - `ibe:ContextSurface -> ibe:hasGeometry -> ibe:GeometricProfile`
   - `ibe:ContextSurface -> ibe:hasOpticalProfile -> ibe:MaterialOpticalProfile`
   - `bem:OpenStudioModel -> bem:hasShadingMapping -> bem:ShadingMapping`
   - `bem:ShadingMapping -> bem:derivedFromContextSurface -> ibe:ContextSurface`
4. 기본값 규칙 적용
   - `material_name = Concrete` & 광학 미지정 → 불투명 콘크리트 프리셋
   - `transmittance` 미지정 → 0.0
5. 동일 `(material × optical signature)` 그룹은 dedup
   - `ibe:MaterialOpticalProfile`, `bem:ShadingConstruction`, `bem:TransmittanceSchedule` 공유
6. TTL 저장
7. TTL 기반으로 `results/openstudio_shading_variables.json` 직렬화
8. `generate_shading_ontology_and_openstudio.py` 호출 (현 구현)

## Step 4 — OSM 삽입
1. `osm/baseline.som` 로드 (기본 baseline OSM)
2. OSM 변수 JSON 기반으로 다음 객체 삽입
   - `OS:ShadingSurfaceGroup` + `OS:ShadingSurface`
   - `OS:Construction` + `OS:StandardOpaqueMaterial`
   - `OS:ScheduleTypeLimits Fractional_0_1`
   - `OS:Schedule:Constant` (`transmittance > 0` 일 때만)
3. `OS:SimulationControl.solarDistribution` → `FullExteriorWithReflections` 갱신
4. handle 일관성 확인 (uuid5 deterministic)
5. `apply_shading_to_calibrated_osm.py` 호출 (현 구현)
6. 결과 OSM의 ShadingSurface 개수·면적·construction/schedule 연결 검증

# 주의사항
- TTL을 우회해 JSON에서 직접 OSM으로 가지 말 것 (single source of truth 원칙 위반)
- legacy `bldg:` prefix/class/property를 새로 만들지 말 것
- 새 TTL에는 최소한 `@prefix ibe:`와 `@prefix bem:`가 있어야 함
- 광학 변수가 OSM에 반영되려면 SolarDistribution 플래그가 반사 모드여야 함
- 기존 OSM에 동일 stable_id 객체가 있으면 중복 삽입 금지 (idempotent)
- `results/openstudio_shading_variables.json`의 `stable_id`와 TTL의 `ibe:stableId`가 일치해야 함
- SQLite는 Step 3/4의 주 저장소가 아니며, ontology와 OSM/결과를 연결하는 보조 저장소임
- 본 agent는 시뮬 실행을 하지 않음 — simul-agent에 위임
