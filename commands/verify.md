---
description: 자동 framework 결과 vs 직접 모델링 결과의 에너지 오차 검증 (Step 7)
---

검증 절차를 외부 평가로 수행하라 (특정 agent에 위임하지 않음).

비교 시나리오 (총 5종 + baseline):
- `baseline` — calibrated only
- `revit_direct` — Revit에서 직접 컨텍스트 추가
- `osm_direct` — OSM에서 직접 추가
- `framework_geometry_only` — 자동 framework, geometry만
- `framework_reflectance` — framework + 반사율
- `framework_reflectance_transmittance` — framework + 반사율 + 투과율

작업:
1. 각 시나리오의 `eplusout.sql` 존재 확인 — 누락 시 사용자에게 시뮬 실행 요청
2. `compare_monthly_energy_sql.py` 확장 호출 — 모든 시나리오 통합 비교
3. 각 framework 시나리오를 `revit_direct` 또는 `osm_direct` 대비 평가
   - 월별 CVRMSE 계산 (임계 ≤ 15%)
   - 연간 NMBE 계산 (임계 ≤ 5%)
4. 결과 표를 `verification_report.md`에 저장
   - 시나리오 × 월별 CVRMSE × 연간 NMBE × 통과 여부
5. 임계 초과 항목은 원인 가설(기본값 매핑, vertices 정렬 등) 제시

완료 후 결과 요약을 사용자에게 보고.
