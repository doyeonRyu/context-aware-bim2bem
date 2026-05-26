---
description: EnergyPlus 시뮬레이션 실행 + 결과를 ontology에 머지 (Step 5)
---

simul-agent subagent에 다음을 요청하라.

## 비교 대상 시나리오 (3개만)

| OSM 파일 | 시나리오 라벨 (컬럼명) |
|---|---|
| `osm/baseline_no_context.osm` | `baseline` |
| `osm/manual_context_geometry.osm` | `manual_context_geometry` |
| `osm/framework_context_enriched.osm` | `framework_context` |

위 3개 OSM 외 다른 시나리오(`revit_direct`, `osm_direct`, `framework_geometry_only`, `framework_reflectance`, `framework_reflectance_transmittance`, `bem_ontology_contexts` 등)는 비교 표/머지 대상에서 제외하라.

## 5-1 EnergyPlus 실행

위 3개 OSM 각각에 대해 반복:
1. `run_energyplus.py --osm <osm_path> --epw <weather.epw>` 호출
   - 자동으로 OSM → IDF 변환 + EnergyPlus 실행
   - 결과: `osm/<run-name>/run/eplusout.sql`
2. 각 시나리오의 `eplusout.sql` 생성 확인

3개 실행 완료 후:
3. `compare_monthly_energy_sql.py` 호출 — 3-시나리오 비교 표 생성
   - 컬럼 순서: `baseline`, `manual_context_geometry`, `framework_context`
4. `generate_monthly_energy_korean_tables.py` 호출 — 한국어 표 생성
   - 동일 컬럼 순서 사용

비교 표 생성 스크립트가 다른 시나리오를 하드코딩하고 있으면, 위 3개만 사용하도록 수정하라.

## 5-2 결과 → TTL + SQLite 머지

1. `merge_results_to_ttl.py` 호출
2. SQL에서 다음 추출
   - 월별/연별 전력(kWh), 가스(Nm³)
   - zone별 cooling/heating load
   - surface별 incident solar (가능한 경우)
3. TTL (`results/testbuilding_brick_extension.ttl`)에는 핵심 메타데이터/요약 KPI만
   - `bem:SimulationScenario`, `bem:SimulationResult`, `bem:ResultMetric`
   - 필요 시 `bem:ShadingMapping -> ibe:ContextSurface` 연결로 surface solar provenance 유지
4. SQLite warehouse (`warehouse/building_context.db`)에는 상세 결과
   - `simulation_runs`, `monthly_results`, `zone_loads`, `surface_solar`, `result_metrics`
5. 시나리오 라벨로 idempotent 처리 (중복 머지 방지)
   - 라벨은 위 3개(`baseline`, `manual_context_geometry`, `framework_context`)만 사용

## 시나리오 라벨 표준 (이번 비교에서 사용할 3개만)

- `baseline` (← `baseline_no_context.osm`)
- `manual_context_geometry` (← `manual_context_geometry.osm`)
- `framework_context` (← `framework_context_enriched.osm`)

기존 TTL/SQLite에 다른 라벨(예: `osm_direct`, `framework_geometry_only`, `framework_reflectance_transmittance` 등)이 남아있으면 그대로 두되, 이번 머지에서는 신규 추가/업데이트하지 않는다.

## 5-3 터미널 출력 (필수)

머지 완료 후 다음 3개 블록을 **그대로 터미널(stdout)에 박스 형태 표**로 출력하라. 마크다운 표가 아닌 ASCII 박스(`┌─┬─┐` `│` `└─┴─┘`)를 사용한다.

### (1) 연간 합계 (kWh / Nm³)

`baseline`, `manual_context_geometry`, `framework_context` 3개 시나리오의 연간 전력(kWh)·가스(Nm³) 합계를 ASCII 박스 표로 출력.

예시 형식:
```
┌─────────────────────────┬───────────┬──────────┐
│        시나리오         │   전력    │   가스   │
├─────────────────────────┼───────────┼──────────┤
│ baseline_no_context     │ 184,355.9 │ 12,082.8 │
│ manual_context_geometry │ 156,827.3 │ 14,880.0 │
│ framework_context       │ 158,421.0 │ 12,202.4 │
└─────────────────────────┴───────────┴──────────┘
```

### (2) 비교 표

3개 비교쌍에 대해 ΔE (kWh), %E, ΔG (Nm³), %G를 ASCII 박스 표로 출력:
- `manual vs baseline`
- `framework vs baseline`
- `framework vs manual`

부호(+/−)와 백분율 소수점 2자리, 천단위 콤마 사용.

예시 형식:
```
┌───────────────────────┬───────────┬─────────┬──────────┬─────────┐
│        비교쌍         │ ΔE (kWh)  │   %E    │ ΔG (Nm³) │   %G    │
├───────────────────────┼───────────┼─────────┼──────────┼─────────┤
│ manual vs baseline    │ −27,528.5 │ −14.93% │ +2,797.1 │ +23.15% │
│ framework vs baseline │ −25,934.9 │ −14.07% │ +119.6   │ +0.99%  │
│ framework vs manual   │ +1,593.6  │ +1.02%  │ −2,677.5 │ −17.99% │
└───────────────────────┴───────────┴─────────┴──────────┴─────────┘
```

### (3) 해석

위 결과를 한 단락(2–4문장)으로 해석. 다음 관점을 포함:
- baseline 대비 manual/framework의 전력(냉방) 감소 폭 비교
- 가스(난방) 변화 폭 차이 → 광학 변수(반사율·투과율) 처리가 일사 획득 균형에 미치는 영향
- framework vs manual 전력 오차가 `/verify` 합격 기준에 부합할 가능성 언급

### (4) 산출물 목록

생성된 파일/DB 경로를 불릿으로 출력:
- `results/monthly_energy_comparison.{csv,md,json}` — 3-way (월별 12행 + Annual Total)
- `warehouse/building_context.db` — `simulation_runs` 3개 행 (라벨 명시)
- `results/testbuilding_brick_extension.ttl` — `bem:SimulationResult × 3`, `bem:ResultMetric × N` (실제 카운트)

완료 후 다음 단계가 `/query` 또는 `/verify`임을 안내.
