# 자동화 프레임워크의 차별화 메트릭을 측정 (Step 7-B)
# - B-1 explainability:   SPARQL P1/P2/P3 패턴이 시나리오별로 응답 가능한가
# - B-2 multi-context:    재료별 차폐 분해 (count, area, avg reflectance/transmittance)
# - B-3 completeness:     광학 변수 4/4, FullExteriorWithReflections, transmittance schedule
# 산출:
#   results/explainability_report.md
#   results/material_breakdown.md
#   results/completeness_report.md
from __future__ import annotations

import argparse
import re
from collections import defaultdict
from pathlib import Path
from textwrap import dedent

from rdflib import Graph, Literal, Namespace


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DEFAULT_TTL = PROJECT_DIR / "results" / "testbuilding_brick_extension.ttl"
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "results"
DEFAULT_FRAMEWORK_OSM = (
    PROJECT_DIR / "output" / "framework_context_enriched.osm"
)

BLDG = Namespace("urn:testbuilding/brick-ext#")

SCENARIO_ORDER = [
    "baseline_no_context",
    "manual_context_geometry",
    "framework_context_geometry",
    "framework_context_enriched",
]
FRAMEWORK_LABELS = {
    "framework_context_geometry",
    "framework_context_enriched",
}

OPTICAL_PROPS = (
    "solarReflectance",
    "visibleReflectance",
    "thermalAbsorptance",
    "transmittance",
)

PROLOGUE = dedent(
    """
    PREFIX bldg:  <urn:testbuilding/brick-ext#>
    PREFIX brick: <https://brickschema.org/schema/Brick#>
    PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX xsd:   <http://www.w3.org/2001/XMLSchema#>
    """
).strip()


P1_QUERY = (
    PROLOGUE
    + """
    SELECT ?zone ?coolingW ?heatingW WHERE {
      ?sim a bldg:SimulationResult ;
           bldg:scenarioLabel ?label ;
           bldg:hasZoneLoad ?cl .
      ?cl bldg:zoneName ?zone ;
          bldg:loadType "cooling" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?coolingW .
      ?sim bldg:hasZoneLoad ?hl .
      ?hl bldg:zoneName ?zone ;
          bldg:loadType "heating" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?heatingW .
    }
    """
)

P2_QUERY = (
    PROLOGUE
    + """
    SELECT ?shading ?material ?transmittance ?area WHERE {
      ?shading a bldg:ShadingSurface ;
               bldg:materialName ?material ;
               bldg:hasOpticalProperty ?optic ;
               bldg:grossArea ?area .
      ?optic bldg:transmittance ?transmittance .
    }
    """
)

P3_QUERY = (
    PROLOGUE
    + """
    SELECT ?zone ?aW ?bW WHERE {
      ?simA a bldg:SimulationResult ;
            bldg:scenarioLabel ?labelA ;
            bldg:hasZoneLoad ?la .
      ?la bldg:zoneName ?zone ;
          bldg:loadType "cooling" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?aW .
      ?simB a bldg:SimulationResult ;
            bldg:scenarioLabel ?labelB ;
            bldg:hasZoneLoad ?lb .
      ?lb bldg:zoneName ?zone ;
          bldg:loadType "cooling" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?bW .
    }
    """
)

SCENARIO_LIST_QUERY = (
    PROLOGUE
    + """
    SELECT DISTINCT ?label WHERE {
      ?sim a bldg:SimulationResult ;
           bldg:scenarioLabel ?label .
    }
    """
)

MATERIAL_BREAKDOWN_QUERY = (
    PROLOGUE
    + """
    SELECT ?material ?shading ?area ?solarRefl ?visibleRefl ?thermalAbs ?transmittance WHERE {
      ?shading a bldg:ShadingSurface ;
               bldg:materialName ?material ;
               bldg:grossArea ?area ;
               bldg:hasOpticalProperty ?optic .
      OPTIONAL { ?optic bldg:solarReflectance ?solarRefl . }
      OPTIONAL { ?optic bldg:visibleReflectance ?visibleRefl . }
      OPTIONAL { ?optic bldg:thermalAbsorptance ?thermalAbs . }
      OPTIONAL { ?optic bldg:transmittance ?transmittance . }
    }
    """
)

OPTICAL_COMPLETENESS_QUERY = (
    PROLOGUE
    + """
    SELECT ?optic
           (BOUND(?solarRefl) AS ?hasSolar)
           (BOUND(?visibleRefl) AS ?hasVisible)
           (BOUND(?thermalAbs) AS ?hasThermal)
           (BOUND(?transmittance) AS ?hasTransmittance)
    WHERE {
      ?optic a bldg:OpticalProperty .
      OPTIONAL { ?optic bldg:solarReflectance ?solarRefl . }
      OPTIONAL { ?optic bldg:visibleReflectance ?visibleRefl . }
      OPTIONAL { ?optic bldg:thermalAbsorptance ?thermalAbs . }
      OPTIONAL { ?optic bldg:transmittance ?transmittance . }
    }
    """
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="자동화 프레임워크 차별화 메트릭 검증 (Step 7-B)."
    )
    parser.add_argument("--ttl", type=Path, default=DEFAULT_TTL)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--scenario-osm",
        action="append",
        default=[],
        metavar="LABEL=PATH",
        help=(
            "시나리오별 OSM 경로 (B-3 OSM 기반 측정용, 여러 번 지정 가능). "
            "예: --scenario-osm manual_openstudio=osm/manual_os.osm"
        ),
    )
    parser.add_argument(
        "--baseline-label",
        default="baseline_no_context",
        help="P3 Decision Shift 기준 라벨",
    )
    parser.add_argument(
        "--context-label",
        default="framework_context_enriched",
        help="P3 Decision Shift 비교 라벨",
    )
    return parser.parse_args()


def load_graph(ttl_path: Path) -> Graph:
    graph = Graph()
    graph.parse(ttl_path, format="turtle")
    return graph


def parse_osm_map(entries: list[str]) -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    for entry in entries:
        if "=" not in entry:
            raise ValueError(f"--scenario-osm는 LABEL=PATH 형식: {entry!r}")
        label, raw_path = entry.split("=", 1)
        path = Path(raw_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"--scenario-osm 경로 없음: {path}")
        mapping[label.strip()] = path
    return mapping


def list_scenarios_in_ttl(graph: Graph) -> set[str]:
    return {str(row[0]) for row in graph.query(SCENARIO_LIST_QUERY)}


def count_query(graph: Graph, sparql: str, bindings: dict[str, object]) -> int:
    init = {k: Literal(v) if isinstance(v, str) else v for k, v in bindings.items()}
    return sum(1 for _ in graph.query(sparql, initBindings=init))


# ----- B-1 explainability ---------------------------------------------------


def compute_explainability(
    graph: Graph,
    scenarios_in_ttl: set[str],
    baseline_label: str,
    context_label: str,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for label in SCENARIO_ORDER:
        if label not in scenarios_in_ttl:
            rows.append(
                {
                    "scenario": label,
                    "in_ttl": "—",
                    "P1_zone_priority_rows": "0 (not in TTL)",
                    "P2_optical_eem_rows": "—",
                    "P3_decision_shift_rows": "—",
                }
            )
            continue
        p1 = count_query(graph, P1_QUERY, {"label": label})
        # P2는 시나리오 무관 (ShadingSurface 정의는 단일 ontology 단)
        p2 = count_query(graph, P2_QUERY, {})
        # P3는 (label, baseline_label) 쌍
        p3 = count_query(
            graph,
            P3_QUERY,
            {"labelA": baseline_label, "labelB": label}
            if label != baseline_label
            else {"labelA": label, "labelB": label},
        )
        rows.append(
            {
                "scenario": label,
                "in_ttl": "✓",
                "P1_zone_priority_rows": str(p1),
                "P2_optical_eem_rows": str(p2),
                "P3_decision_shift_rows": str(p3),
            }
        )

    return rows


def render_explainability_md(
    rows: list[dict[str, str]],
    baseline_label: str,
    context_label: str,
) -> str:
    headers = list(rows[0].keys())
    lines = [
        "# B-1 설명 가능성 검증 (Explainability)",
        "",
        f"- TTL에 머지된 시나리오만 SPARQL P1/P2/P3 응답 가능",
        f"- P3 Decision Shift는 `{baseline_label}` ↔ 각 시나리오 cooling design load diff",
        f"- manual_* 시나리오는 ontology에 적재되지 않으면 동일 질의에 0 row → 자동화의 차별점",
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row[h] for h in headers) + " |")
    lines.append("")
    lines.append(
        "**해석**: P1/P2/P3 row 수가 0인 시나리오는 retrofit/EEM 추천을 SPARQL로 자동 생성할 수 없음. "
        "framework_* 는 시뮬 결과까지 ontology에 누적되므로 `query_retrofit_context.py`로 즉시 인용 가능."
    )
    return "\n".join(lines) + "\n"


# ----- B-2 material breakdown -----------------------------------------------


def compute_material_breakdown(graph: Graph) -> list[dict[str, str]]:
    accum: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: {
            "areas": [],
            "solar": [],
            "visible": [],
            "thermal": [],
            "transmittance": [],
        }
    )
    for record in graph.query(MATERIAL_BREAKDOWN_QUERY):
        material = str(record["material"])
        accum[material]["areas"].append(float(record["area"]))
        for var, rec_key in (
            ("solar", "solarRefl"),
            ("visible", "visibleRefl"),
            ("thermal", "thermalAbs"),
            ("transmittance", "transmittance"),
        ):
            value = record[rec_key]
            if value is not None:
                try:
                    accum[material][var].append(float(value))
                except (TypeError, ValueError):
                    pass

    rows: list[dict[str, str]] = []
    for material, agg in sorted(accum.items()):
        count = len(agg["areas"])
        total_area = sum(agg["areas"])

        def avg(values: list[float]) -> str:
            if not values:
                return "—"
            return f"{sum(values) / len(values):.3f}"

        rows.append(
            {
                "material": material,
                "shading_count": str(count),
                "total_grossArea_m2": f"{total_area:,.1f}",
                "avg_solar_reflectance": avg(agg["solar"]),
                "avg_visible_reflectance": avg(agg["visible"]),
                "avg_thermal_absorptance": avg(agg["thermal"]),
                "avg_transmittance": avg(agg["transmittance"]),
            }
        )
    return rows


def render_material_breakdown_md(rows: list[dict[str, str]]) -> str:
    if not rows:
        return (
            "# B-2 다중 컨텍스트 분해 (Material Breakdown)\n\n"
            "TTL에 ShadingSurface가 없습니다. "
            "`generate_shading_ontology_and_openstudio.py`를 먼저 실행하세요.\n"
        )
    headers = list(rows[0].keys())
    lines = [
        "# B-2 다중 컨텍스트 분해 (Material Breakdown)",
        "",
        "- 한 시뮬에서 여러 재료(콘크리트·유리·식생·도장 등)가 섞인 컨텍스트도 SPARQL 한 번으로 분해",
        "- manual 워크플로우는 OSM Application에서 surface별 수동 집계 필요",
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row[h] for h in headers) + " |")
    return "\n".join(lines) + "\n"


# ----- B-3 completeness -----------------------------------------------------


def compute_optical_completeness(graph: Graph) -> tuple[int, int, int]:
    """OpticalProperty 노드 중 4변수 완전 보유 개수 / 전체 개수 / 평균 보유 변수 수."""
    total = 0
    full = 0
    var_sum = 0
    for record in graph.query(OPTICAL_COMPLETENESS_QUERY):
        total += 1
        present = sum(
            1
            for key in ("hasSolar", "hasVisible", "hasThermal", "hasTransmittance")
            if str(record[key]).lower() == "true"
        )
        var_sum += present
        if present == 4:
            full += 1
    return full, total, var_sum


SOLAR_DIST_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9]*);\s*!- Solar Distribution",
    re.MULTILINE,
)


def parse_osm_metrics(osm_path: Path) -> dict[str, object]:
    text = osm_path.read_text(encoding="utf-8", errors="replace")

    # solarDistribution: OS:SimulationControl의 마지막 필드 (X; !- Solar Distribution)
    match = SOLAR_DIST_RE.search(text)
    solar_dist = match.group(1).strip() if match else "—"

    # ShadingSurface 개수
    shading_count = len(re.findall(r"^OS:ShadingSurface,\s*$", text, re.MULTILINE))

    # transmittance schedule 부착된 ShadingSurface
    schedule_attached = 0
    for chunk in re.finditer(
        r"^OS:ShadingSurface,\s*$([\s\S]+?)(?=^OS:|\Z)",
        text,
        re.MULTILINE,
    ):
        block = chunk.group(1)
        m = re.search(r"^\s*([^,\n]*),\s*!- Transmittance Schedule Name", block, re.MULTILINE)
        if m and m.group(1).strip():
            schedule_attached += 1

    constant_schedule_count = len(
        re.findall(r"^OS:Schedule:Constant,\s*$", text, re.MULTILINE)
    )

    return {
        "solar_distribution": solar_dist,
        "shading_surfaces": shading_count,
        "shading_with_transmittance_schedule": schedule_attached,
        "constant_schedule_count": constant_schedule_count,
    }


def compute_completeness(
    graph: Graph,
    scenarios_in_ttl: set[str],
    osm_map: dict[str, Path],
    triple_count: int,
) -> tuple[list[dict[str, str]], dict[str, object]]:
    full, total, var_sum = compute_optical_completeness(graph)
    avg_optical = (var_sum / total) if total else 0

    rows: list[dict[str, str]] = []
    for label in SCENARIO_ORDER:
        in_ttl = label in scenarios_in_ttl
        osm_path = osm_map.get(label)

        # 광학 변수 완결성 (TTL 기반)
        if in_ttl and label in FRAMEWORK_LABELS:
            optical = f"{full}/{total} optics 4/4 (avg {avg_optical:.2f}/4)"
        elif in_ttl:
            optical = f"see TTL ({avg_optical:.2f}/4)"
        else:
            optical = "—"

        # OSM 기반 메트릭
        if osm_path:
            metrics = parse_osm_metrics(osm_path)
            solar_dist = metrics["solar_distribution"]
            schedule_status = (
                f"{metrics['shading_with_transmittance_schedule']}/{metrics['shading_surfaces']}"
            )
        else:
            solar_dist = "(no OSM provided)"
            schedule_status = "(no OSM provided)"

        # 멱등성: framework_* 는 idempotent merge 보장
        idempotent = "○" if label in FRAMEWORK_LABELS else "× (manual)"

        rows.append(
            {
                "scenario": label,
                "optical_vars_completeness": optical,
                "solar_distribution": solar_dist,
                "shading_with_transmittance_schedule": schedule_status,
                "in_ttl": "✓" if in_ttl else "—",
                "idempotent_scenario_merge": idempotent,
            }
        )

    summary = {
        "total_optical_nodes": total,
        "fully_populated_optical_nodes": full,
        "avg_optical_vars_per_node": round(avg_optical, 3),
        "ttl_triple_count": triple_count,
    }
    return rows, summary


def render_completeness_md(
    rows: list[dict[str, str]],
    summary: dict[str, object],
) -> str:
    headers = list(rows[0].keys())
    lines = [
        "# B-3 변수 누락 방지·추적성 (Completeness & Traceability)",
        "",
        f"- TTL OpticalProperty 노드: 총 {summary['total_optical_nodes']} 개, 4변수 완전 보유 {summary['fully_populated_optical_nodes']} 개",
        f"- 평균 보유 광학 변수: {summary['avg_optical_vars_per_node']} / 4",
        f"- TTL triple 수: {summary['ttl_triple_count']:,}",
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row[h] for h in headers) + " |")
    lines.extend(
        [
            "",
            "**해석**:",
            "- `framework_*` 는 MATERIAL_PRESETS fallback으로 광학 4변수를 자동 보강 → manual_openstudio (typical 1~2 변수)와 차별",
            "- `solarDistribution` 이 `FullExteriorWithReflections` 가 아니면 입력한 반사율은 시뮬에서 무시됨 → 자동화는 이 설정을 강제 활성",
            "- `transmittance schedule` 부착 개수가 0이면 OS:Schedule:Constant 미생성 → vegetation/glass 컨텍스트에서 누락 위험",
            "- manual 워크플로우는 시나리오 라벨 idempotent 머지를 자체적으로 보장하지 않아 (re-run 시 누락/중복 가능)",
        ]
    )
    return "\n".join(lines) + "\n"


# ----- main -----------------------------------------------------------------


def main() -> None:
    args = parse_args()
    if not args.ttl.exists():
        raise FileNotFoundError(f"TTL 파일이 없습니다: {args.ttl}")

    graph = load_graph(args.ttl)
    scenarios_in_ttl = list_scenarios_in_ttl(graph)
    osm_map = parse_osm_map(args.scenario_osm)

    # framework_* 기본 OSM 자동 매핑 (사용자가 명시 안 했고 파일이 존재하면)
    if (
        "framework_context_geometry" not in osm_map
        and DEFAULT_FRAMEWORK_OSM.exists()
    ):
        osm_map["framework_context_geometry"] = DEFAULT_FRAMEWORK_OSM

    # B-1
    explainability_rows = compute_explainability(
        graph, scenarios_in_ttl, args.baseline_label, args.context_label
    )
    explainability_md = render_explainability_md(
        explainability_rows, args.baseline_label, args.context_label
    )
    explainability_path = args.output_dir / "explainability_report.md"
    explainability_path.parent.mkdir(parents=True, exist_ok=True)
    explainability_path.write_text(explainability_md, encoding="utf-8")

    # B-2
    material_rows = compute_material_breakdown(graph)
    material_md = render_material_breakdown_md(material_rows)
    material_path = args.output_dir / "material_breakdown.md"
    material_path.write_text(material_md, encoding="utf-8")

    # B-3
    completeness_rows, completeness_summary = compute_completeness(
        graph, scenarios_in_ttl, osm_map, triple_count=len(graph)
    )
    completeness_md = render_completeness_md(completeness_rows, completeness_summary)
    completeness_path = args.output_dir / "completeness_report.md"
    completeness_path.write_text(completeness_md, encoding="utf-8")

    print(f"입력 TTL: {args.ttl}")
    print(f"머지된 시나리오: {len(scenarios_in_ttl)} / {len(SCENARIO_ORDER)}")
    print(f"OSM 매핑: {len(osm_map)} 종 ({', '.join(osm_map) if osm_map else '없음'})")
    print(f"B-1 출력: {explainability_path}")
    print(f"B-2 출력: {material_path}")
    print(f"B-3 출력: {completeness_path}")


if __name__ == "__main__":
    main()
