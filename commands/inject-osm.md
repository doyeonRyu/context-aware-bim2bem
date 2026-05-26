---
description: 직렬화된 OSM 변수를 baseline OSM에 자동 삽입 (Step 4)
---

openstudio-generator subagent에 다음을 요청하라.

작업:
1. 입력 OSM 로드: `osm/baseline_no_context.osm` (default; `--input-osm` 로 오버라이드 가능)
2. 입력 JSON 로드: `results/openstudio_shading_variables.json` (`--input-openstudio-json`)
3. 다음 객체를 텍스트 렌더링 → `OS:WeatherFile,` 직전 위치에 삽입
   - `OS:ScheduleTypeLimits` (필요 시)
   - `OS:Schedule:Constant` (transmittance > 0 인 그룹에 한해)
   - `OS:Material` (반사율·흡수율 = solar/visible/thermal absorptance 반영) + `OS:AdditionalProperties`
   - `OS:Construction` (단일 material layer) + `OS:AdditionalProperties`
   - `OS:ShadingSurfaceGroup` (Building/Site/Space 타입 자동 분기)
   - `OS:ShadingSurface` (vertices, transmittance schedule handle 연결) + `OS:AdditionalProperties` (gbXMLId/displayName/CADObjectId)
4. 출력 OSM 저장: `osm/framework_context_enriched.osm` (`--output-osm`)
5. openstudio SDK가 설치돼 있으면 SDK로 OSM 재로딩 후
   `OS:SimulationControl.solarDistribution = FullExteriorWithReflections` (또는 payload `simulation_control.solar_distribution`) 갱신·재저장
   - SDK 미설치 시: 갱신 스킵, 수동 확인 안내 메시지 출력
   - `--skip-simulation-control` 플래그로 명시적 스킵 가능
6. Idempotency 보장
   - Handle: `uuid5(NAMESPACE, "kind::name|stable_id")` deterministic
   - 동일 `stable_id` ShadingSurface, 동일 Name 객체는 중복 삽입하지 않음 (텍스트 매칭)
7. 검증 보고
   - 입력/출력 경로
   - 새로 반영한 shading surface 수
   - 새로 추가한 transmittance schedule 수
   - SimulationControl 갱신 여부(또는 스킵 사유)

현 구현은 `code/apply_shading_to_calibrated_osm.py` 를 호출.

완료 후 다음 단계가 `/simulate` 임을 안내.
