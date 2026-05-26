# 통합 TTL에 머지된 6 시나리오의 에너지 결과를 비교 표로 출력 (Step 7-A)
# - 입력: results/testbuilding_brick_extension.ttl (merge_results_to_ttl.py 누적 머지)
# - 출력: results/scenario_matrix_annual.{csv,md}, results/scenario_matrix_monthly.{csv,md}
# - 결측 시나리오는 "(not run)"으로 표기 → 일부만 실행해도 표가 깨지지 않음
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from textwrap import dedent

from rdflib import Graph, Literal, Namespace
from rdflib.namespace import XSD


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DEFAULT_TTL = PROJECT_DIR / "results" / "testbuilding_brick_extension.ttl"
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "results"

BLDG = Namespace("urn:testbuilding/brick-ext#")

SCENARIO_ORDER = [
    "baseline_no_context",
    "manual_context_geometry",
    "framework_context_geometry",
    "framework_context_enriched",
]
BASELINE_LABEL = "baseline_no_context"

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

PROLOGUE = dedent(
    """
    PREFIX bldg:  <urn:testbuilding/brick-ext#>
    PREFIX brick: <https://brickschema.org/schema/Brick#>
    PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX xsd:   <http://www.w3.org/2001/XMLSchema#>
    """
).strip()


SCENARIO_LIST_QUERY = (
    PROLOGUE
    + """
    SELECT DISTINCT ?label WHERE {
      ?sim a bldg:SimulationResult ;
           bldg:scenarioLabel ?label .
    }
    """
)


FACILITY_VALUE_QUERY = (
    PROLOGUE
    + """
    SELECT ?value WHERE {
      ?sim a bldg:SimulationResult ;
           bldg:scenarioLabel ?label ;
           bldg:hasZoneLoad ?z .
      ?z bldg:zoneName "Total Facility" ;
         bldg:loadType ?loadType ;
         bldg:period ?period ;
         bldg:valueNumeric ?value .
    }
    """
)


PEAK_DESIGN_QUERY = (
    PROLOGUE
    + """
    SELECT (MAX(?value) AS ?peak) WHERE {
      ?sim a bldg:SimulationResult ;
           bldg:scenarioLabel ?label ;
           bldg:hasZoneLoad ?z .
      ?z bldg:loadType ?loadType ;
         bldg:period "DesignDay" ;
         bldg:valueNumeric ?value .
    }
    """
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="시나리오 에너지 결과 비교 표 생성 (Step 7-A)."
    )
    parser.add_argument("--ttl", type=Path, default=DEFAULT_TTL)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--baseline-label",
        default=BASELINE_LABEL,
        help="Δ vs baseline 계산 기준",
    )
    return parser.parse_args()


def load_graph(ttl_path: Path) -> Graph:
    graph = Graph()
    graph.parse(ttl_path, format="turtle")
    return graph


def query_single_value(
    graph: Graph,
    sparql: str,
    bindings: dict[str, object],
) -> float | None:
    rows = list(
        graph.query(
            sparql,
            initBindings={k: Literal(v) if isinstance(v, str) else v for k, v in bindings.items()},
        )
    )
    if not rows:
        return None
    raw = rows[0][0]
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def list_scenarios_in_ttl(graph: Graph) -> set[str]:
    return {str(row[0]) for row in graph.query(SCENARIO_LIST_QUERY)}


def collect_scenario_data(
    graph: Graph,
    scenarios_in_ttl: set[str],
) -> dict[str, dict[str, object]]:
    data: dict[str, dict[str, object]] = {}
    for label in SCENARIO_ORDER:
        if label not in scenarios_in_ttl:
            data[label] = {"present": False}
            continue
        annual_elec = query_single_value(
            graph,
            FACILITY_VALUE_QUERY,
            {"label": label, "loadType": "electricity", "period": "Annual"},
        )
        annual_gas = query_single_value(
            graph,
            FACILITY_VALUE_QUERY,
            {"label": label, "loadType": "gas", "period": "Annual"},
        )
        peak_cooling = query_single_value(
            graph,
            PEAK_DESIGN_QUERY,
            {"label": label, "loadType": "cooling"},
        )
        peak_heating = query_single_value(
            graph,
            PEAK_DESIGN_QUERY,
            {"label": label, "loadType": "heating"},
        )
        monthly_elec: dict[str, float | None] = {}
        monthly_gas: dict[str, float | None] = {}
        for month in MONTHS:
            monthly_elec[month] = query_single_value(
                graph,
                FACILITY_VALUE_QUERY,
                {"label": label, "loadType": "electricity", "period": month},
            )
            monthly_gas[month] = query_single_value(
                graph,
                FACILITY_VALUE_QUERY,
                {"label": label, "loadType": "gas", "period": month},
            )
        data[label] = {
            "present": True,
            "annual_elec_kwh": annual_elec,
            "annual_gas_nm3": annual_gas,
            "peak_cooling_w": peak_cooling,
            "peak_heating_w": peak_heating,
            "monthly_elec_kwh": monthly_elec,
            "monthly_gas_nm3": monthly_gas,
        }
    return data


def fmt_num(value: float | None, decimals: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value:,.{decimals}f}"


def fmt_delta_pct(value: float | None, baseline: float | None) -> str:
    if value is None or baseline is None or baseline == 0:
        return "—"
    pct = (value - baseline) / baseline * 100.0
    return f"{pct:+.1f} %"


def build_annual_rows(
    data: dict[str, dict[str, object]],
    baseline_label: str,
) -> list[dict[str, str]]:
    baseline = data.get(baseline_label, {})
    base_elec = baseline.get("annual_elec_kwh") if baseline.get("present") else None
    base_gas = baseline.get("annual_gas_nm3") if baseline.get("present") else None

    rows: list[dict[str, str]] = []
    for label in SCENARIO_ORDER:
        entry = data[label]
        if not entry.get("present"):
            rows.append(
                {
                    "scenario": label,
                    "annual_electricity_kwh": "(not run)",
                    "delta_elec_vs_baseline": "—",
                    "annual_gas_nm3": "(not run)",
                    "delta_gas_vs_baseline": "—",
                    "peak_cooling_w": "—",
                    "peak_heating_w": "—",
                }
            )
            continue
        rows.append(
            {
                "scenario": label,
                "annual_electricity_kwh": fmt_num(entry.get("annual_elec_kwh"), 0),
                "delta_elec_vs_baseline": fmt_delta_pct(
                    entry.get("annual_elec_kwh"), base_elec
                ),
                "annual_gas_nm3": fmt_num(entry.get("annual_gas_nm3"), 0),
                "delta_gas_vs_baseline": fmt_delta_pct(
                    entry.get("annual_gas_nm3"), base_gas
                ),
                "peak_cooling_w": fmt_num(entry.get("peak_cooling_w"), 0),
                "peak_heating_w": fmt_num(entry.get("peak_heating_w"), 0),
            }
        )
    return rows


def build_monthly_rows(
    data: dict[str, dict[str, object]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for month in MONTHS:
        for fuel_key, fuel_label, decimals in (
            ("monthly_elec_kwh", "electricity_kwh", 1),
            ("monthly_gas_nm3", "gas_nm3", 1),
        ):
            row: dict[str, str] = {"month": month, "fuel": fuel_label}
            for label in SCENARIO_ORDER:
                entry = data[label]
                if not entry.get("present"):
                    row[label] = "(not run)"
                else:
                    monthly = entry.get(fuel_key) or {}
                    row[label] = fmt_num(monthly.get(month), decimals)
            rows.append(row)
    return rows


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_markdown_table(
    path: Path,
    rows: list[dict[str, str]],
    title: str,
    note: str = "",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = list(rows[0].keys())
    lines = [f"# {title}", ""]
    if note:
        lines.extend([note, ""])
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(row[h] for h in headers) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    args = parse_args()
    if not args.ttl.exists():
        raise FileNotFoundError(f"TTL 파일이 없습니다: {args.ttl}")

    graph = load_graph(args.ttl)
    scenarios_in_ttl = list_scenarios_in_ttl(graph)
    data = collect_scenario_data(graph, scenarios_in_ttl)

    annual_rows = build_annual_rows(data, args.baseline_label)
    monthly_rows = build_monthly_rows(data)

    annual_csv = args.output_dir / "scenario_matrix_annual.csv"
    annual_md = args.output_dir / "scenario_matrix_annual.md"
    monthly_csv = args.output_dir / "scenario_matrix_monthly.csv"
    monthly_md = args.output_dir / "scenario_matrix_monthly.md"

    write_csv(annual_csv, annual_rows)
    write_markdown_table(
        annual_md,
        annual_rows,
        "시나리오 연간 에너지 비교 (Step 7-A)",
        note=(
            f"기준(Δ baseline): `{args.baseline_label}`. "
            f"TTL에 머지된 시나리오: {len(scenarios_in_ttl)} / {len(SCENARIO_ORDER)} 종."
        ),
    )
    write_csv(monthly_csv, monthly_rows)
    write_markdown_table(
        monthly_md,
        monthly_rows,
        "시나리오 월별 에너지 매트릭스 (Step 7-A)",
        note="(month × fuel) × scenario. 결측은 `(not run)` 또는 `—`.",
    )

    summary = {
        "ttl": str(args.ttl),
        "scenarios_in_ttl": sorted(scenarios_in_ttl),
        "scenarios_missing": sorted(set(SCENARIO_ORDER) - scenarios_in_ttl),
        "outputs": {
            "annual_csv": str(annual_csv),
            "annual_md": str(annual_md),
            "monthly_csv": str(monthly_csv),
            "monthly_md": str(monthly_md),
        },
    }
    summary_path = args.output_dir / "scenario_matrix_summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"입력 TTL: {args.ttl}")
    print(f"머지된 시나리오: {len(scenarios_in_ttl)} / {len(SCENARIO_ORDER)}")
    if summary["scenarios_missing"]:
        print(f"미실행: {', '.join(summary['scenarios_missing'])}")
    print(f"출력: {annual_md}, {monthly_md}, {summary_path}")


if __name__ == "__main__":
    main()
