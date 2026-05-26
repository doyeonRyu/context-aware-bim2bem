# 3개 EnergyPlus eplusout.sql 결과의 월별 전력(kWh)·가스(Nm³) 사용량을 CSV/MD/JSON으로 비교
# 시나리오: baseline / manual_context_geometry / framework_context
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
OUTPUT_DIR = PROJECT_DIR / "output"

DEFAULT_SQL_BASELINE = OUTPUT_DIR / "baseline_no_context" / "run" / "eplusout.sql"
DEFAULT_SQL_MANUAL = OUTPUT_DIR / "manual_context_geometry" / "run" / "eplusout.sql"
DEFAULT_SQL_FRAMEWORK = OUTPUT_DIR / "framework_context_enriched" / "run" / "eplusout.sql"

RESULTS_DIR = PROJECT_DIR / "results"
DEFAULT_OUTPUT_CSV = RESULTS_DIR / "monthly_energy_comparison.csv"
DEFAULT_OUTPUT_MD = RESULTS_DIR / "monthly_energy_comparison.md"
DEFAULT_OUTPUT_JSON = RESULTS_DIR / "monthly_energy_comparison.json"

MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

ELECTRICITY_REPORT = "BUILDING ENERGY PERFORMANCE - ELECTRICITY"
GAS_REPORT = "BUILDING ENERGY PERFORMANCE - NATURAL GAS"
JOULES_PER_KWH = 3_600_000.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="3개 eplusout.sql 파일의 월별 전력(kWh) 및 가스(Nm3) 사용량을 비교합니다."
    )
    parser.add_argument("--sql-baseline", type=Path, default=DEFAULT_SQL_BASELINE)
    parser.add_argument("--label-baseline", default="baseline")
    parser.add_argument("--sql-manual", type=Path, default=DEFAULT_SQL_MANUAL)
    parser.add_argument("--label-manual", default="manual_context_geometry")
    parser.add_argument("--sql-framework", type=Path, default=DEFAULT_SQL_FRAMEWORK)
    parser.add_argument("--label-framework", default="framework_context")
    parser.add_argument("--gas-mj-per-nm3", type=float, default=37.3)
    parser.add_argument("--output-csv", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_OUTPUT_MD)
    parser.add_argument("--output-json", type=Path, default=DEFAULT_OUTPUT_JSON)
    return parser.parse_args()


def load_monthly_joules(sql_path: Path, report_name: str) -> dict[str, float]:
    con = sqlite3.connect(sql_path)
    cur = con.cursor()
    query = """
        SELECT RowName, SUM(CAST(TRIM(Value) AS REAL)) AS total_j
        FROM TabularDataWithStrings
        WHERE ReportName = ?
          AND TableName = 'Custom Monthly Report'
          AND RowName IN ({})
          AND TRIM(Value) <> ''
          AND ColumnName NOT IN ('', 'Annual Sum or Average', 'Minimum of Months', 'Maximum of Months')
        GROUP BY RowName
    """.format(",".join("?" for _ in MONTHS))
    params = [report_name, *MONTHS]
    rows = cur.execute(query, params).fetchall()
    con.close()

    monthly = {month: 0.0 for month in MONTHS}
    for month, total_j in rows:
        monthly[month] = float(total_j or 0.0)
    return monthly


def joules_to_kwh(value_j: float) -> float:
    return value_j / JOULES_PER_KWH


def joules_to_nm3(value_j: float, gas_mj_per_nm3: float) -> float:
    return value_j / (gas_mj_per_nm3 * 1_000_000.0)


def extract_monthly_energy(sql_path: Path, gas_mj_per_nm3: float) -> dict[str, dict[str, float]]:
    electricity_j = load_monthly_joules(sql_path, ELECTRICITY_REPORT)
    gas_j = load_monthly_joules(sql_path, GAS_REPORT)

    return {
        month: {
            "electricity_kwh": joules_to_kwh(electricity_j[month]),
            "gas_nm3": joules_to_nm3(gas_j[month], gas_mj_per_nm3),
        }
        for month in MONTHS
    }


def build_rows(
    label_baseline: str,
    data_baseline: dict[str, dict[str, float]],
    label_manual: str,
    data_manual: dict[str, dict[str, float]],
    label_framework: str,
    data_framework: dict[str, dict[str, float]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for month in MONTHS:
        b_elec = data_baseline[month]["electricity_kwh"]
        m_elec = data_manual[month]["electricity_kwh"]
        f_elec = data_framework[month]["electricity_kwh"]
        b_gas = data_baseline[month]["gas_nm3"]
        m_gas = data_manual[month]["gas_nm3"]
        f_gas = data_framework[month]["gas_nm3"]
        rows.append(
            {
                "month": month,
                f"{label_baseline}_electricity_kwh": round(b_elec, 3),
                f"{label_manual}_electricity_kwh": round(m_elec, 3),
                f"{label_framework}_electricity_kwh": round(f_elec, 3),
                f"{label_baseline}_gas_nm3": round(b_gas, 3),
                f"{label_manual}_gas_nm3": round(m_gas, 3),
                f"{label_framework}_gas_nm3": round(f_gas, 3),
            }
        )

    total_b_elec = sum(data_baseline[month]["electricity_kwh"] for month in MONTHS)
    total_m_elec = sum(data_manual[month]["electricity_kwh"] for month in MONTHS)
    total_f_elec = sum(data_framework[month]["electricity_kwh"] for month in MONTHS)
    total_b_gas = sum(data_baseline[month]["gas_nm3"] for month in MONTHS)
    total_m_gas = sum(data_manual[month]["gas_nm3"] for month in MONTHS)
    total_f_gas = sum(data_framework[month]["gas_nm3"] for month in MONTHS)
    rows.append(
        {
            "month": "Annual Total",
            f"{label_baseline}_electricity_kwh": round(total_b_elec, 3),
            f"{label_manual}_electricity_kwh": round(total_m_elec, 3),
            f"{label_framework}_electricity_kwh": round(total_f_elec, 3),
            f"{label_baseline}_gas_nm3": round(total_b_gas, 3),
            f"{label_manual}_gas_nm3": round(total_m_gas, 3),
            f"{label_framework}_gas_nm3": round(total_f_gas, 3),
        }
    )
    return rows


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_markdown(path: Path, rows: list[dict[str, object]]) -> None:
    headers = list(rows[0].keys())
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(row[header]) for header in headers) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    args = parse_args()
    data_baseline = extract_monthly_energy(args.sql_baseline, args.gas_mj_per_nm3)
    data_manual = extract_monthly_energy(args.sql_manual, args.gas_mj_per_nm3)
    data_framework = extract_monthly_energy(args.sql_framework, args.gas_mj_per_nm3)

    rows = build_rows(
        args.label_baseline, data_baseline,
        args.label_manual, data_manual,
        args.label_framework, data_framework,
    )

    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.output_csv, rows)
    write_markdown(args.output_md, rows)
    write_json(
        args.output_json,
        {
            "sql_baseline": str(args.sql_baseline),
            "label_baseline": args.label_baseline,
            "sql_manual": str(args.sql_manual),
            "label_manual": args.label_manual,
            "sql_framework": str(args.sql_framework),
            "label_framework": args.label_framework,
            "gas_mj_per_nm3": args.gas_mj_per_nm3,
            "rows": rows,
        },
    )

    print(f"비교 기준 baseline: {args.sql_baseline}")
    print(f"비교 기준 manual: {args.sql_manual}")
    print(f"비교 기준 framework: {args.sql_framework}")
    print(f"출력 CSV: {args.output_csv}")
    print(f"출력 Markdown: {args.output_md}")
    print(f"출력 JSON: {args.output_json}")
    print(f"월별 행 수: {len(rows)}")


if __name__ == "__main__":
    main()
