---
description: Step 1–5 파이프라인 일괄 실행 (자연어 컨텍스트 → 시뮬 결과 + TTL 머지)
argument-hint: <자연어 컨텍스트 시나리오>
---

전체 파이프라인을 순차 실행하라.

자연어 시나리오:
$ARGUMENTS

순서:
1. **Step 1** — bim-generator에 시나리오 전달, BIM에 컨텍스트 객체 생성
   - 실패 시 중단, 사용자 보고
2. **Step 2** — json-parser로 `shading_delta.json` 추출
   - 스키마 검증 실패 시 중단
3. **Step 3** — openstudio-generator로 TTL 적재 + OSM 변수 직렬화
4. **Step 4** — openstudio-generator로 calibrated OSM에 자동 삽입
5. **Step 5** — simul-agent로 EnergyPlus 실행 + 결과 TTL 머지

각 단계 완료 시 짧은 요약을 출력하고, 다음 단계로 진행 전 치명적 에러가 있는지 확인.

완료 후:
- `/query`로 retrofit 추천을 받거나
- `/verify`로 검증 절차를 진행할지 사용자에게 안내.
