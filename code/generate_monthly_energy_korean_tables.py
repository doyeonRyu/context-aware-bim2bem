# baseline / manual_context_geometry / framework_context 세 시나리오 결과를 한국어 월별 비교표(MD/CSV)로 생성
from __future__ import annotations

import csv
from pathlib import Path

from compare_monthly_energy_sql import MONTHS, extract_monthly_energy


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
OUTPUT_DIR = PROJECT_DIR / "output"
RESULTS_DIR = PROJECT_DIR / "results"
GAS_MJ_PER_NM3 = 37.3

SQL_BASELINE = OUTPUT_DIR / "baseline_no_context" / "run" / "eplusout.sql"
SQL_MANUAL = OUTPUT_DIR / "manual_context_geometry" / "run" / "eplusout.sql"
SQL_FRAMEWORK = OUTPUT_DIR / "framework_context_enriched" / "run" / "eplusout.sql"

OUTPUT_MD = RESULTS_DIR / "monthly_energy_comparison_korean.md"
OUTPUT_CSV = RESULTS_DIR / "monthly_energy_comparison_korean.csv"

MONTH_NAMES_KO = {
    "January": "1월",
    "February": "2월",
    "March": "3월",
    "April": "4월",
    "May": "5월",
    "June": "6월",
    "July": "7월",
    "August": "8월",
    "September": "9월",
    "October": "10월",
    "November": "11월",
    "December": "12월",
    "Annual Total": "연간 합계",
}


def make_rows_3way(
    label_a: str,
    data_a: dict[str, dict[str, float]],
    label_b: str,
    data_b: dict[str, dict[str, float]],
    label_c: str,
    data_c: dict[str, dict[str, float]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for month in MONTHS:
        elec_a = round(data_a[month]["electricity_kwh"], 3)
        elec_b = round(data_b[month]["electricity_kwh"], 3)
        elec_c = round(data_c[month]["electricity_kwh"], 3)
        gas_a = round(data_a[month]["gas_nm3"], 3)
        gas_b = round(data_b[month]["gas_nm3"], 3)
        gas_c = round(data_c[month]["gas_nm3"], 3)
        rows.append(
            {
                "월": MONTH_NAMES_KO[month],
                f"{label_a}_전력(kWh)": elec_a,
                f"{label_b}_전력(kWh)": elec_b,
                f"{label_c}_전력(kWh)": elec_c,
                f"{label_a}_가스(Nm3)": gas_a,
                f"{label_b}_가스(Nm3)": gas_b,
                f"{label_c}_가스(Nm3)": gas_c,
            }
        )

    total_elec_a = round(sum(data_a[m]["electricity_kwh"] for m in MONTHS), 3)
    total_elec_b = round(sum(data_b[m]["electricity_kwh"] for m in MONTHS), 3)
    total_elec_c = round(sum(data_c[m]["electricity_kwh"] for m in MONTHS), 3)
    total_gas_a = round(sum(data_a[m]["gas_nm3"] for m in MONTHS), 3)
    total_gas_b = round(sum(data_b[m]["gas_nm3"] for m in MONTHS), 3)
    total_gas_c = round(sum(data_c[m]["gas_nm3"] for m in MONTHS), 3)
    rows.append(
        {
            "월": MONTH_NAMES_KO["Annual Total"],
            f"{label_a}_전력(kWh)": total_elec_a,
            f"{label_b}_전력(kWh)": total_elec_b,
            f"{label_c}_전력(kWh)": total_elec_c,
            f"{label_a}_가스(Nm3)": total_gas_a,
            f"{label_b}_가스(Nm3)": total_gas_b,
            f"{label_c}_가스(Nm3)": total_gas_c,
        }
    )
    return rows


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    headers = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def format_markdown_table(rows: list[dict[str, object]]) -> str:
    headers = list(rows[0].keys())
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(row[header]) for header in headers) + " |")
    return "\n".join(lines)


def main() -> None:
    baseline = extract_monthly_energy(SQL_BASELINE, GAS_MJ_PER_NM3)
    manual = extract_monthly_energy(SQL_MANUAL, GAS_MJ_PER_NM3)
    framework = extract_monthly_energy(SQL_FRAMEWORK, GAS_MJ_PER_NM3)

    rows = make_rows_3way(
        "baseline", baseline,
        "manual_context_geometry", manual,
        "framework_context", framework,
    )

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(OUTPUT_CSV, rows)

    markdown = "\n\n".join(
        [
            "# 월별 에너지 및 가스 소비량 비교 표 (3-시나리오)",
            "## baseline / manual_context_geometry / framework_context",
            format_markdown_table(rows),
        ]
    )
    OUTPUT_MD.write_text(markdown + "\n", encoding="utf-8")

    print(f"출력 Markdown: {OUTPUT_MD}")
    print(f"출력 CSV: {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
