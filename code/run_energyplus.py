# OSM → IDF 변환 후 EnergyPlus 실행 (Step 5-1)
# - openstudio SDK로 ForwardTranslator 호출 → in.idf 저장
# - EnergyPlus subprocess 실행 → osm/<run_dir>/eplusout.sql 생성
# - WSL 환경(.exe)에서 실행 시 wslpath로 자동 변환
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DEFAULT_OSM = PROJECT_DIR / "output" / "framework_context_enriched.osm"
DEFAULT_EPW = PROJECT_DIR / "KOR_KG_Seoul-Seongnam.AP.471110_TMYx.2011-2025.epw"
DEFAULT_OUTPUT_DIR_BASE = PROJECT_DIR / "output"
DEFAULT_TTL = PROJECT_DIR / "results" / "testbuilding_brick_extension.ttl"
DEFAULT_WAREHOUSE_DB = PROJECT_DIR / "warehouse" / "building_context.db"

ENERGYPLUS_SEARCH_GLOBS = [
    "/usr/local/EnergyPlus*/energyplus",
    "/usr/local/EnergyPlus*/energyplus.exe",
    "/opt/EnergyPlus*/energyplus",
    "/mnt/c/openstudioapplication-*/EnergyPlus/energyplus.exe",
    "/mnt/c/EnergyPlusV*/energyplus.exe",
    "/mnt/c/Program Files/EnergyPlus*/energyplus.exe",
    "C:/openstudioapplication-*/EnergyPlus/energyplus.exe",
    "C:/EnergyPlusV*/energyplus.exe",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="OSM을 IDF로 변환하고 EnergyPlus를 실행합니다."
    )
    parser.add_argument("--osm", type=Path, default=DEFAULT_OSM)
    parser.add_argument("--epw", type=Path, default=DEFAULT_EPW)
    parser.add_argument(
        "--run-name",
        default="",
        help="osm/<run-name>/run/ 하위에 결과 저장. 미지정 시 OSM 파일명에서 자동 생성",
    )
    parser.add_argument(
        "--output-base",
        type=Path,
        default=DEFAULT_OUTPUT_DIR_BASE,
        help="결과 디렉토리 부모 (기본: project/output)",
    )
    parser.add_argument(
        "--energyplus",
        default=os.environ.get("ENERGYPLUS_EXE", ""),
        help="EnergyPlus 실행 파일 경로 (미지정 시 자동 탐색)",
    )
    parser.add_argument(
        "--annual",
        action="store_true",
        default=True,
        help="연간 시뮬레이션 강제 (-a 플래그)",
    )
    parser.add_argument(
        "--design-day-only",
        action="store_true",
        help="DesignDay만 실행 (-D 플래그). --annual 무시",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="IDF 변환만 수행하고 EnergyPlus는 실행하지 않음",
    )
    parser.add_argument(
        "--run-readvars",
        action="store_true",
        help="EnergyPlus 후처리(-r, ReadVarsESO) 실행",
    )
    parser.add_argument(
        "--scenario-label",
        default="",
        help="결과 머지용 시나리오 라벨. 미지정 시 run-name 사용",
    )
    parser.add_argument(
        "--ttl",
        type=Path,
        default=DEFAULT_TTL,
        help="결과를 머지할 TTL 경로",
    )
    parser.add_argument(
        "--warehouse-db",
        type=Path,
        default=DEFAULT_WAREHOUSE_DB,
        help="상세 결과를 적재할 SQLite DB 경로",
    )
    parser.add_argument(
        "--skip-merge-results",
        action="store_true",
        help="시뮬레이션 후 TTL/SQLite 적재를 생략",
    )
    parser.add_argument(
        "--gas-mj-per-nm3",
        type=float,
        default=37.3,
        help="가스 환산 계수 (merge_results_to_ttl.py 전달용)",
    )
    return parser.parse_args()


def find_energyplus_executable(provided: str) -> str:
    if provided:
        if not Path(provided).exists():
            raise FileNotFoundError(f"EnergyPlus 실행 파일이 없습니다: {provided}")
        return provided

    which_result = shutil.which("energyplus")
    if which_result:
        return which_result

    for pattern in ENERGYPLUS_SEARCH_GLOBS:
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[-1]

    raise FileNotFoundError(
        "EnergyPlus 실행 파일을 찾지 못했습니다. "
        "--energyplus 인자 또는 ENERGYPLUS_EXE 환경변수로 지정하세요."
    )


def to_executable_path(path: Path, exe: str) -> str:
    """Windows EnergyPlus .exe를 WSL에서 호출할 때 인자 경로를 윈도우 형식으로 변환."""
    is_windows_exe = exe.lower().endswith(".exe")
    if not is_windows_exe:
        return str(path)
    if shutil.which("wslpath") is None:
        return str(path)
    try:
        result = subprocess.run(
            ["wslpath", "-w", str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError:
        return str(path)


def derive_run_name(osm_path: Path, override: str) -> str:
    if override:
        return override
    return osm_path.stem


STANDARD_MONTHLY_REPORTS = """
Output:Table:Monthly,
  Building Energy Performance - Electricity, !- Name
  2,                                      !- Digits After Decimal
  InteriorLights:Electricity,             !- Variable or Meter Name 1
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 1
  ExteriorLights:Electricity,             !- Variable or Meter Name 2
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 2
  InteriorEquipment:Electricity,          !- Variable or Meter Name 3
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 3
  ExteriorEquipment:Electricity,          !- Variable or Meter Name 4
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 4
  Fans:Electricity,                       !- Variable or Meter Name 5
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 5
  Pumps:Electricity,                      !- Variable or Meter Name 6
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 6
  Heating:Electricity,                    !- Variable or Meter Name 7
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 7
  Cooling:Electricity,                    !- Variable or Meter Name 8
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 8
  HeatRejection:Electricity,              !- Variable or Meter Name 9
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 9
  Humidifier:Electricity,                 !- Variable or Meter Name 10
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 10
  HeatRecovery:Electricity,               !- Variable or Meter Name 11
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 11
  WaterSystems:Electricity,               !- Variable or Meter Name 12
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 12
  Refrigeration:Electricity,              !- Variable or Meter Name 13
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 13
  Cogeneration:Electricity,               !- Variable or Meter Name 14
  SumOrAverage;                           !- Aggregation Type for Variable or Meter 14

Output:Table:Monthly,
  Building Energy Performance - Natural Gas, !- Name
  2,                                      !- Digits After Decimal
  InteriorEquipment:NaturalGas,           !- Variable or Meter Name 1
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 1
  ExteriorEquipment:NaturalGas,           !- Variable or Meter Name 2
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 2
  Heating:NaturalGas,                     !- Variable or Meter Name 3
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 3
  Cooling:NaturalGas,                     !- Variable or Meter Name 4
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 4
  WaterSystems:NaturalGas,                !- Variable or Meter Name 5
  SumOrAverage,                           !- Aggregation Type for Variable or Meter 5
  Cogeneration:NaturalGas,                !- Variable or Meter Name 6
  SumOrAverage;                           !- Aggregation Type for Variable or Meter 6

OutputControl:Table:Style,
  HTML;                                   !- Column Separator

Output:SQLite,
  SimpleAndTabular;                       !- Option Type
"""


def translate_osm_to_idf(osm_path: Path, idf_path: Path) -> None:
    try:
        import openstudio  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "openstudio Python SDK가 필요합니다. `pip install openstudio` 후 재시도하세요."
        ) from exc

    loaded = openstudio.osversion.VersionTranslator().loadModel(
        openstudio.path(str(osm_path))
    )
    if not loaded.is_initialized():
        raise RuntimeError(f"OSM 파일을 불러오지 못했습니다: {osm_path}")
    model = loaded.get()

    forward_translator = openstudio.energyplus.ForwardTranslator()
    workspace = forward_translator.translateModel(model)
    workspace.save(openstudio.path(str(idf_path)), True)

    # OpenStudio Application의 reporting measure가 추가하던 표준 Building Energy
    # Performance 월별 표 + SQLite 출력을 ForwardTranslator만으로는 얻을 수 없으므로
    # IDF에 직접 append (compare_monthly_energy_sql.py가 이 표를 읽음).
    existing = idf_path.read_text(encoding="utf-8")
    appended_blocks: list[str] = []
    for block in STANDARD_MONTHLY_REPORTS.strip().split("\n\n"):
        first_line = block.lstrip().split(",", 1)[0].strip()
        if first_line and first_line not in existing:
            appended_blocks.append(block)
    if appended_blocks:
        idf_path.write_text(
            existing.rstrip() + "\n\n" + "\n\n".join(appended_blocks) + "\n",
            encoding="utf-8",
        )


def run_energyplus_subprocess(
    energyplus_exe: str,
    idf_path: Path,
    epw_path: Path,
    run_dir: Path,
    *,
    design_day_only: bool,
    run_readvars: bool,
) -> int:
    cmd = [
        energyplus_exe,
        "-w",
        to_executable_path(epw_path, energyplus_exe),
        "-d",
        to_executable_path(run_dir, energyplus_exe),
    ]
    if run_readvars:
        cmd.append("-r")
    if design_day_only:
        cmd.append("-D")
    else:
        cmd.append("-a")
    cmd.append(to_executable_path(idf_path, energyplus_exe))

    print("실행 명령:", " ".join(cmd))
    try:
        completed = subprocess.run(cmd, check=False)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 4551:
            raise RuntimeError(
                "Windows Application Control 정책이 EnergyPlus 실행 파일을 차단했습니다. "
                "현재 경로가 차단된 경우 OpenStudio 번들 EnergyPlus 경로를 "
                "--energyplus로 직접 지정해 재시도하세요. "
                "예: C:\\openstudioapplication-1.11.0\\EnergyPlus\\energyplus.exe"
            ) from exc
        raise
    return completed.returncode


def project_pythonpath() -> str:
    site_packages = PROJECT_DIR / ".venv" / "lib" / "python3.12" / "site-packages"
    existing = os.environ.get("PYTHONPATH", "")
    if site_packages.exists():
        return str(site_packages) if not existing else f"{site_packages}:{existing}"
    return existing


def merge_results(
    *,
    sql_path: Path,
    ttl_path: Path,
    scenario_label: str,
    epw_path: Path,
    osm_path: Path,
    warehouse_db: Path,
    gas_mj_per_nm3: float,
) -> int:
    merge_script = BASE_DIR / "merge_results_to_ttl.py"
    cmd = [
        sys.executable,
        str(merge_script),
        "--sql",
        str(sql_path),
        "--ttl",
        str(ttl_path),
        "--label",
        scenario_label,
        "--epw",
        str(epw_path),
        "--model-path",
        str(osm_path),
        "--warehouse-db",
        str(warehouse_db),
        "--gas-mj-per-nm3",
        str(gas_mj_per_nm3),
    ]
    env = dict(os.environ)
    pythonpath = project_pythonpath()
    if pythonpath:
        env["PYTHONPATH"] = pythonpath
    print("결과 머지 명령:", " ".join(cmd))
    completed = subprocess.run(cmd, check=False, env=env)
    return completed.returncode


def main() -> int:
    args = parse_args()

    if not args.osm.exists():
        raise FileNotFoundError(f"OSM 파일이 없습니다: {args.osm}")
    if not args.epw.exists():
        raise FileNotFoundError(f"EPW 파일이 없습니다: {args.epw}")

    run_name = derive_run_name(args.osm, args.run_name)
    run_dir = args.output_base / run_name / "run"
    run_dir.mkdir(parents=True, exist_ok=True)

    idf_path = run_dir / "in.idf"
    print(f"입력 OSM: {args.osm}")
    print(f"기상 EPW: {args.epw}")
    print(f"결과 디렉토리: {run_dir}")

    translate_osm_to_idf(args.osm, idf_path)
    print(f"IDF 저장: {idf_path}")

    if args.dry_run:
        print("--dry-run 지정: EnergyPlus 실행 생략")
        return 0

    energyplus_exe = find_energyplus_executable(args.energyplus)
    print(f"EnergyPlus 실행 파일: {energyplus_exe}")

    return_code = run_energyplus_subprocess(
        energyplus_exe,
        idf_path,
        args.epw,
        run_dir,
        design_day_only=args.design_day_only,
        run_readvars=args.run_readvars,
    )

    sql_path = run_dir / "eplusout.sql"
    err_path = run_dir / "eplusout.err"

    if return_code != 0:
        print(f"EnergyPlus return code: {return_code}", file=sys.stderr)
        if err_path.exists():
            print(f"오류 로그 확인: {err_path}", file=sys.stderr)
        return return_code

    if not sql_path.exists():
        print(
            f"경고: eplusout.sql이 생성되지 않았습니다. {err_path} 확인 필요.",
            file=sys.stderr,
        )
        return 1

    print(f"성공: {sql_path}")
    if args.skip_merge_results:
        return 0

    scenario_label = args.scenario_label or run_name
    merge_return_code = merge_results(
        sql_path=sql_path,
        ttl_path=args.ttl,
        scenario_label=scenario_label,
        epw_path=args.epw,
        osm_path=args.osm,
        warehouse_db=args.warehouse_db,
        gas_mj_per_nm3=args.gas_mj_per_nm3,
    )
    if merge_return_code != 0:
        print("경고: 결과 TTL/SQLite 머지 단계가 실패했습니다.", file=sys.stderr)
        return merge_return_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
