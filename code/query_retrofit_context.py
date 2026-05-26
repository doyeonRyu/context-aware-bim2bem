# 통합 TTL에 SPARQL 질의 → P1/P2/P3 패턴 → retrofit_recommendation.md 출력 (Step 6)
# - P1: 차폐 강도별 zone retrofit 우선순위
# - P2: 광학 속성(반사율/투과율) 기반 EEM 후보
# - P3: baseline ↔ context 시나리오 Decision Shift diff
# 결과 dict는 LLM grounding 블록으로 변환되어 자연어 추천 문서에 삽입됨.
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
from textwrap import dedent

from rdflib import Graph, Literal, Namespace
from rdflib.namespace import RDF, RDFS, XSD


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DEFAULT_TTL = PROJECT_DIR / "results" / "testbuilding_brick_extension.ttl"
DEFAULT_OUTPUT = PROJECT_DIR / "results" / "retrofit_recommendation.md"
VERIFICATION_OUTPUT = PROJECT_DIR / "results" / "sparql_verification.md"

BLDG = Namespace("urn:testbuilding/brick-ext#")

PROLOGUE = dedent(
    """
    PREFIX bldg:  <urn:testbuilding/brick-ext#>
    PREFIX brick: <https://brickschema.org/schema/Brick#>
    PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX xsd:   <http://www.w3.org/2001/XMLSchema#>
    """
).strip()


# P1: 시나리오 zone 설계부하(cooling/heating) + 전체 차폐 면적 합계
P1_QUERY = (
    PROLOGUE
    + """
    SELECT ?zone ?coolingW ?heatingW WHERE {
      ?sim a bldg:SimulationResult ;
           bldg:scenarioLabel ?label .
      ?sim bldg:hasZoneLoad ?cl .
      ?cl bldg:zoneName ?zone ;
          bldg:loadType "cooling" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?coolingW .
      ?sim bldg:hasZoneLoad ?hl .
      ?hl bldg:zoneName ?zone ;
          bldg:loadType "heating" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?heatingW .
      FILTER(?label = ?targetLabel)
    }
    ORDER BY DESC(?coolingW)
    """
)


# P1 보조: 시나리오 차폐 면적 합계
P1_SHADING_AREA_QUERY = (
    PROLOGUE
    + """
    SELECT (SUM(?area) AS ?totalArea) (COUNT(?ss) AS ?surfaceCount) WHERE {
      ?ss a bldg:ShadingSurface ;
          bldg:grossArea ?area .
    }
    """
)


# P2: 광학 속성 임계 ≥ threshold 인 ShadingSurface
P2_QUERY = (
    PROLOGUE
    + """
    SELECT ?shading ?material ?transmittance ?area WHERE {
      ?shading a bldg:ShadingSurface ;
               bldg:materialName ?material ;
               bldg:hasOpticalProperty ?optic ;
               bldg:grossArea ?area .
      ?optic bldg:transmittance ?transmittance .
      FILTER(?transmittance >= ?threshold)
    }
    ORDER BY DESC(?area)
    """
)


# P3: 두 시나리오 zone 부하 차이
P3_QUERY = (
    PROLOGUE
    + """
    SELECT ?zone ?baselineW ?contextW WHERE {
      ?simA a bldg:SimulationResult ;
            bldg:scenarioLabel ?baselineLabel ;
            bldg:hasZoneLoad ?la .
      ?la bldg:zoneName ?zone ;
          bldg:loadType "cooling" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?baselineW .
      ?simB a bldg:SimulationResult ;
            bldg:scenarioLabel ?contextLabel ;
            bldg:hasZoneLoad ?lb .
      ?lb bldg:zoneName ?zone ;
          bldg:loadType "cooling" ;
          bldg:period "DesignDay" ;
          bldg:valueNumeric ?contextW .
    }
    """
)


# Q1: 차폐 객체별 재료·광학 4변수 조회 (도시 맥락 적재 점검)
Q1_QUERY = (
    PROLOGUE
    + """
    SELECT ?surface ?material ?solRefl ?visRefl ?thermAbs ?trans WHERE {
      ?surface a bldg:ShadingSurface ;
               bldg:materialName ?material ;
               bldg:hasOpticalProperty ?optic .
      ?optic bldg:solarReflectance ?solRefl ;
             bldg:visibleReflectance ?visRefl ;
             bldg:thermalAbsorptance ?thermAbs ;
             bldg:transmittance ?trans .
    }
    ORDER BY ?material
    """
)


# Q2: 시나리오별 연간 facility 부하 (시뮬 결과 머지 점검)
Q2_QUERY = (
    PROLOGUE
    + """
    SELECT ?scenario ?loadType ?value ?unit WHERE {
      ?sim a bldg:SimulationResult ;
           bldg:scenarioLabel ?scenario ;
           bldg:hasZoneLoad ?load .
      ?load bldg:loadType ?loadType ;
            bldg:period "Annual" ;
            bldg:zoneName "Total Facility" ;
            bldg:valueNumeric ?value ;
            bldg:valueUnit ?unit .
    }
    ORDER BY ?scenario ?loadType
    """
)


# Q3: RevitElement ↔ ShadingSurface stableId 조인 (BIM 매핑 무결성 점검)
Q3_QUERY = (
    PROLOGUE
    + """
    SELECT ?stableId ?revitElementId ?revit ?shading WHERE {
      ?revit a bldg:RevitElement ;
             bldg:stableId ?stableId ;
             bldg:revitElementId ?revitElementId .
      ?shading a bldg:ShadingSurface ;
               bldg:stableId ?stableId .
    }
    ORDER BY ?stableId
    """
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="통합 TTL에 SPARQL 질의를 던져 retrofit/EEM 추천을 생성합니다."
    )
    parser.add_argument("--ttl", type=Path, default=DEFAULT_TTL)
    parser.add_argument(
        "--pattern",
        choices=("p1", "p2", "p3", "all"),
        default="all",
    )
    parser.add_argument(
        "--target-label",
        default="framework_context_enriched",
        help="P1 대상 시나리오 라벨",
    )
    parser.add_argument(
        "--baseline-label",
        default="baseline_no_context",
        help="P3 비교 기준(baseline) 시나리오 라벨",
    )
    parser.add_argument(
        "--context-label",
        default="framework_context_enriched",
        help="P3 비교 대상(context 반영) 시나리오 라벨",
    )
    parser.add_argument(
        "--transmittance-threshold",
        type=float,
        default=0.0,
        help="P2 transmittance 임계값 (>= threshold)",
    )
    parser.add_argument("--query", default="", help="자연어 질의(메타데이터로 기록)")
    parser.add_argument(
        "--mode",
        choices=("recommendation", "verification"),
        default="recommendation",
        help="recommendation: P1/P2/P3 retrofit 추천 | verification: Q1/Q2/Q3 동작 검증",
    )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--append",
        action="store_true",
        help="기존 리포트에 append (기본은 덮어쓰기)",
    )
    return parser.parse_args()


def load_graph(ttl_path: Path) -> Graph:
    graph = Graph()
    graph.parse(ttl_path, format="turtle")
    return graph


def coerce_binding(value: object) -> object:
    # rdflib의 initBindings는 Python str을 자동으로 RDF literal로 변환하지 않으므로
    # 명시적으로 Literal/Numeric을 감싸준다.
    if isinstance(value, str):
        return Literal(value)
    if isinstance(value, bool):
        return Literal(value, datatype=XSD.boolean)
    if isinstance(value, int):
        return Literal(value, datatype=XSD.integer)
    if isinstance(value, float):
        return Literal(value, datatype=XSD.double)
    return value


def run_query(
    graph: Graph,
    sparql: str,
    init_bindings: dict[str, object] | None = None,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    bindings = {key: coerce_binding(val) for key, val in (init_bindings or {}).items()}
    for record in graph.query(sparql, initBindings=bindings):
        row: dict[str, str] = {}
        for var in record.labels:
            value = record[var]
            row[str(var)] = "" if value is None else str(value)
        rows.append(row)
    return rows


def detect_pattern(natural_query: str, default: str) -> str:
    text = natural_query.lower()
    if not text:
        return default
    if any(keyword in text for keyword in ("retrofit", "우선순위", "priority")):
        return "p1"
    if any(keyword in text for keyword in ("transmit", "투과", "반사", "reflect", "eem")):
        return "p2"
    if any(keyword in text for keyword in ("decision", "shift", "diff", "비교", "차이")):
        return "p3"
    return default


def format_table(rows: list[dict[str, str]]) -> str:
    if not rows:
        return "_(결과 없음)_"
    headers = list(rows[0].keys())
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row.get(h, "") for h in headers) + " |")
    return "\n".join(lines)


def grounding_block(title: str, rows: list[dict[str, str]]) -> str:
    if not rows:
        return f"### 사실 (TTL에서 추출) — {title}\n- (TTL에 해당 결과 없음)"
    facts: list[str] = [f"### 사실 (TTL에서 추출) — {title}"]
    for row in rows[:10]:
        kv = ", ".join(f"{k}={v}" for k, v in row.items())
        facts.append(f"- {kv}")
    if len(rows) > 10:
        facts.append(f"- … (+{len(rows) - 10} rows)")
    return "\n".join(facts)


def llm_recommendation_stub(pattern: str, rows: list[dict[str, str]]) -> str:
    if not rows:
        return "데이터가 없어 추천을 생성하지 않았습니다. 시뮬 결과 머지 여부를 확인하세요."
    if pattern == "p1":
        top = rows[0]
        zone = top.get("zone", "?")
        cooling = top.get("coolingW", "?")
        return (
            f"- 우선순위 1순위: zone `{zone}` (설계 냉방부하 {cooling} W)\n"
            "- 권장: 외피 단열 보강 또는 차폐(외부 블라인드) 추가 검토\n"
            "- 근거: 위 표의 cooling/heating 설계부하 및 차폐 면적 분포"
        )
    if pattern == "p2":
        return (
            "- 임계 이상 광학 속성을 가진 차폐면이 식별됨\n"
            "- 권장 EEM: 창 SHGC 강화 / 외피 반사율 도장 / 식생 차폐 도입\n"
            "- 근거: 위 표의 transmittance·material·면적"
        )
    if pattern == "p3":
        return (
            "- 두 시나리오 간 cooling 설계부하 차이 분포 확인\n"
            "- 차이가 큰 zone은 retrofit 우선순위가 바뀐 후보\n"
            "- 권장: Decision Shift 큰 zone부터 우선 검토"
        )
    return "패턴 미지원"


def section(
    title: str,
    pattern: str,
    rows: list[dict[str, str]],
) -> str:
    parts = [
        f"## {title}",
        "",
        format_table(rows),
        "",
        grounding_block(title, rows),
        "",
        "### LLM 추천",
        llm_recommendation_stub(pattern, rows),
        "",
    ]
    return "\n".join(parts)


def build_report(
    natural_query: str,
    sections: list[str],
) -> str:
    timestamp = datetime.now(timezone.utc).isoformat()
    header = [
        "# Retrofit / EEM 추천 리포트",
        "",
        f"- 생성 시각(UTC): {timestamp}",
    ]
    if natural_query:
        header.extend(["- 자연어 질의:", "", f"> {natural_query}", ""])
    else:
        header.append("")
    return "\n".join(header) + "\n" + "\n".join(sections)


def verification_section(
    title: str,
    description: str,
    rows: list[dict[str, str]],
) -> str:
    parts = [
        f"## {title}",
        "",
        f"_{description}_",
        "",
        f"**응답 행 수**: {len(rows)}",
        "",
        format_table(rows),
        "",
    ]
    return "\n".join(parts)


def build_verification_report(
    ttl_path: Path,
    q1_rows: list[dict[str, str]],
    q2_rows: list[dict[str, str]],
    q3_rows: list[dict[str, str]],
) -> str:
    timestamp = datetime.now(timezone.utc).isoformat()
    header = [
        "# 통합 TTL SPARQL 검증 질의 결과",
        "",
        f"- 생성 시각(UTC): {timestamp}",
        f"- 입력 TTL: {ttl_path}",
        "",
        "본 리포트는 §3.4에 정의된 세 가지 검증 질의(Q1–Q3)의 응답을 기록한다. "
        "도시 맥락 적재(Q1), 시뮬 결과 머지(Q2), BIM 매핑 무결성(Q3)을 점검한다.",
        "",
    ]
    sections = [
        verification_section(
            "Q1. 차폐 객체별 재료·광학 4변수 조회",
            "각 ShadingSurface에 연결된 재료명과 광학 4변수(태양 반사율·가시 반사율·열 흡수율·투과율)를 반환. "
            "도시 맥락 데이터 적재 여부와 hasOpticalProperty 관계의 일관성을 확인.",
            q1_rows,
        ),
        verification_section(
            "Q2. 시나리오별 연간 부하 비교",
            "각 SimulationResult에 연결된 ZoneLoad 중 Total Facility의 연간(Annual) 합계 값을 시나리오별로 비교. "
            "시뮬 결과가 시나리오 라벨로 정상 분리·머지되었는지 확인.",
            q2_rows,
        ),
        verification_section(
            "Q3. RevitElement ↔ ShadingSurface stableId 조인",
            "동일한 stableId를 공유하는 RevitElement와 ShadingSurface 쌍을 조인. "
            "BIM 정보와 온톨로지 노드 사이의 식별자 매핑 무결성을 점검.",
            q3_rows,
        ),
    ]
    return "\n".join(header) + "\n" + "\n".join(sections)


def write_report(path: Path, report_text: str, append: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if append and path.exists():
        existing = path.read_text(encoding="utf-8").rstrip()
        path.write_text(
            existing + "\n\n---\n\n" + report_text,
            encoding="utf-8",
        )
    else:
        path.write_text(report_text, encoding="utf-8")


def main() -> None:
    args = parse_args()
    graph = load_graph(args.ttl)

    if args.mode == "verification":
        q1 = run_query(graph, Q1_QUERY)
        q2 = run_query(graph, Q2_QUERY)
        q3 = run_query(graph, Q3_QUERY)
        output_path = args.output or VERIFICATION_OUTPUT
        report_text = build_verification_report(args.ttl, q1, q2, q3)
        write_report(output_path, report_text, args.append)
        print(f"입력 TTL: {args.ttl}")
        print(f"검증 모드: Q1={len(q1)}행 Q2={len(q2)}행 Q3={len(q3)}행")
        print(f"출력 리포트: {output_path}")
        return

    requested = args.pattern
    if requested == "all":
        active_patterns = ["p1", "p2", "p3"]
    elif args.query:
        active_patterns = [detect_pattern(args.query, requested)]
    else:
        active_patterns = [requested]

    sections_md: list[str] = []

    if "p1" in active_patterns:
        rows = run_query(
            graph,
            P1_QUERY,
            init_bindings={"targetLabel": args.target_label},
        )
        sections_md.append(
            section(f"P1 차폐 강도별 zone retrofit 우선순위 ({args.target_label})", "p1", rows)
        )

    if "p2" in active_patterns:
        rows = run_query(
            graph,
            P2_QUERY,
            init_bindings={"threshold": args.transmittance_threshold},
        )
        sections_md.append(
            section(
                f"P2 광학 속성(transmittance ≥ {args.transmittance_threshold}) 기반 EEM 후보",
                "p2",
                rows,
            )
        )

    if "p3" in active_patterns:
        rows = run_query(
            graph,
            P3_QUERY,
            init_bindings={
                "baselineLabel": args.baseline_label,
                "contextLabel": args.context_label,
            },
        )
        sections_md.append(
            section(
                f"P3 Decision Shift ({args.baseline_label} → {args.context_label})",
                "p3",
                rows,
            )
        )

    output_path = args.output or DEFAULT_OUTPUT
    report_text = build_report(args.query, sections_md)
    write_report(output_path, report_text, args.append)

    print(f"입력 TTL: {args.ttl}")
    print(f"실행 패턴: {','.join(active_patterns)}")
    print(f"출력 리포트: {output_path}")


if __name__ == "__main__":
    main()
