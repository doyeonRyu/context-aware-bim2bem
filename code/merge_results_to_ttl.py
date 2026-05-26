from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD

from init_sqlite_warehouse import initialize_schema


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DEFAULT_TTL = PROJECT_DIR / "results" / "testbuilding_brick_extension.ttl"
DEFAULT_SQL = (
    PROJECT_DIR
    / "output"
    / "TestBuilding_calibrated_with_ontology_shading"
    / "run"
    / "eplusout.sql"
)
DEFAULT_DB = PROJECT_DIR / "warehouse" / "building_context.db"
BASELINE_LABEL = "baseline_no_context"
DEFAULT_LABEL = "framework_context_enriched"

BRICK = Namespace("https://brickschema.org/schema/Brick#")
BOT = Namespace("https://w3id.org/bot#")
IBE = Namespace("urn:ontology:ibe#")
BEM = Namespace("urn:ontology:bem#")
SB = Namespace("urn:ontology:testbuilding#")

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
ELECTRICITY_REPORT = "BUILDING ENERGY PERFORMANCE - ELECTRICITY"
GAS_REPORT = "BUILDING ENERGY PERFORMANCE - NATURAL GAS"
JOULES_PER_KWH = 3_600_000.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="EnergyPlus 결과(.sql)를 BEM/IBE TTL과 SQLite warehouse에 반영합니다."
    )
    parser.add_argument("--sql", type=Path, default=DEFAULT_SQL)
    parser.add_argument("--ttl", type=Path, default=DEFAULT_TTL)
    parser.add_argument("--label", default=DEFAULT_LABEL, help="시나리오 라벨 (idempotent key)")
    parser.add_argument("--epw", default="", help="기상 파일 경로(메타데이터용)")
    parser.add_argument("--model-path", default="", help="실행에 사용한 OSM 경로")
    parser.add_argument("--warehouse-db", type=Path, default=DEFAULT_DB)
    parser.add_argument(
        "--gas-mj-per-nm3",
        type=float,
        default=37.3,
        help="가스 환산 계수 (MJ/Nm3)",
    )
    parser.add_argument(
        "--output-ttl",
        type=Path,
        default=None,
        help="저장 경로(기본은 --ttl 덮어쓰기)",
    )
    parser.add_argument(
        "--skip-sqlite",
        action="store_true",
        help="SQLite warehouse 적재를 생략합니다.",
    )
    return parser.parse_args()


def safe_id(value: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in value).strip("_") or "Unnamed"


def bind_namespaces(graph: Graph) -> None:
    graph.bind("brick", BRICK, override=True)
    graph.bind("bot", BOT, override=True)
    graph.bind("ibe", IBE, override=True)
    graph.bind("bem", BEM, override=True)
    graph.bind("sb", SB, override=True)
    graph.bind("owl", OWL, override=True)
    graph.bind("rdfs", RDFS, override=True)
    graph.bind("xsd", XSD, override=True)


def fetch_monthly_joules(cur: sqlite3.Cursor, report_name: str) -> dict[str, float]:
    placeholders = ",".join("?" for _ in MONTHS)
    query = f"""
        SELECT RowName, SUM(CAST(TRIM(Value) AS REAL)) AS total_j
        FROM TabularDataWithStrings
        WHERE ReportName = ?
          AND TableName = 'Custom Monthly Report'
          AND RowName IN ({placeholders})
          AND TRIM(Value) <> ''
          AND ColumnName NOT IN ('', 'Annual Sum or Average', 'Minimum of Months', 'Maximum of Months')
        GROUP BY RowName
    """
    rows = cur.execute(query, [report_name, *MONTHS]).fetchall()
    monthly = {month: 0.0 for month in MONTHS}
    for month, value in rows:
        monthly[month] = float(value or 0.0)
    return monthly


def fetch_zone_design_loads(cur: sqlite3.Cursor) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for table_name, key in (
        ("Zone Sensible Cooling", "cooling_w"),
        ("Zone Sensible Heating", "heating_w"),
    ):
        rows = cur.execute(
            """
            SELECT RowName, TRIM(Value)
            FROM TabularDataWithStrings
            WHERE ReportName = 'HVACSizingSummary'
              AND TableName = ?
              AND ColumnName = 'Calculated Design Load'
              AND TRIM(Value) <> ''
            """,
            (table_name,),
        ).fetchall()
        for zone_name, value in rows:
            result.setdefault(zone_name, {})[key] = float(value)
    return result


def fetch_annual_surface_incident_solar(cur: sqlite3.Cursor) -> dict[str, float]:
    rows = cur.execute(
        """
        SELECT RowName, TRIM(Value)
        FROM TabularDataWithStrings
        WHERE ReportName = 'EnvelopeSummary'
          AND TableName LIKE '%Opaque Exterior%'
          AND ColumnName LIKE '%Solar%'
          AND TRIM(Value) <> ''
        """
    ).fetchall()
    surface_to_value: dict[str, float] = {}
    for surface_name, value in rows:
        try:
            surface_to_value[surface_name] = float(value)
        except ValueError:
            continue
    return surface_to_value


def get_primary_building(graph: Graph) -> URIRef:
    for building in graph.subjects(RDF.type, BRICK.Building):
        if isinstance(building, URIRef):
            return building
    raise RuntimeError("TTL에서 brick:Building 인스턴스를 찾지 못했습니다.")


def get_primary_site(graph: Graph) -> URIRef | None:
    for site in graph.subjects(RDF.type, BOT.Site):
        if isinstance(site, URIRef):
            return site
    return None


def get_weather_location(graph: Graph, epw: str) -> URIRef | None:
    if epw:
        for weather in graph.subjects(RDF.type, IBE.WeatherLocation):
            epw_value = graph.value(weather, IBE.epwFilePath)
            if epw_value is not None and str(epw_value) == epw:
                return weather  # exact match
        epw_name = Path(epw).name
        for weather in graph.subjects(RDF.type, IBE.WeatherLocation):
            epw_value = graph.value(weather, IBE.epwFilePath)
            if epw_value is not None and Path(str(epw_value)).name == epw_name:
                return weather
    site = get_primary_site(graph)
    if site is not None:
        value = graph.value(site, IBE.hasWeatherLocation)
        if isinstance(value, URIRef):
            return value
    return None


def ensure_model(
    graph: Graph,
    building_uri: URIRef,
    label: str,
    model_path: str,
) -> URIRef:
    if model_path:
        for model in graph.subjects(RDF.type, BEM.OpenStudioModel):
            existing = graph.value(model, BEM.modelPath)
            if existing is not None and str(existing) == model_path:
                graph.add((building_uri, BEM.hasEnergyModel, model))
                return model

    safe_label = safe_id(label)
    if label == BASELINE_LABEL:
        model_uri = SB.BaselineOpenStudioModel
    else:
        model_uri = SB[f"OpenStudioModel_{safe_label}"]
        if (model_uri, RDF.type, BEM.OpenStudioModel) not in graph:
            graph.add((model_uri, RDF.type, BEM.OpenStudioModel))
            graph.add((model_uri, RDFS.label, Literal(f"{label} OpenStudio Model")))
    if model_path:
        graph.set((model_uri, BEM.modelPath, Literal(model_path)))
    graph.set((model_uri, BEM.representsBuilding, building_uri))
    graph.add((building_uri, BEM.hasEnergyModel, model_uri))
    return model_uri


def ensure_scenario(
    graph: Graph,
    model_uri: URIRef,
    label: str,
    weather_uri: URIRef | None,
) -> URIRef:
    for scenario in graph.subjects(BEM.scenarioLabel, Literal(label)):
        if isinstance(scenario, URIRef):
            graph.add((model_uri, BEM.hasSimulationScenario, scenario))
            if weather_uri is not None:
                graph.set((scenario, BEM.usesWeatherLocation, weather_uri))
            return scenario

    scenario_uri = SB.BaselineScenario if label == BASELINE_LABEL else SB[f"Scenario_{safe_id(label)}"]
    graph.add((scenario_uri, RDF.type, BEM.SimulationScenario))
    graph.set((scenario_uri, RDFS.label, Literal(f"{label} Scenario")))
    graph.set((scenario_uri, BEM.scenarioLabel, Literal(label)))
    if weather_uri is not None:
        graph.set((scenario_uri, BEM.usesWeatherLocation, weather_uri))
    graph.add((model_uri, BEM.hasSimulationScenario, scenario_uri))
    return scenario_uri


def remove_prior_results(graph: Graph, scenario_uri: URIRef, label: str) -> int:
    removed = 0
    targets: set[URIRef] = set()
    for _, _, result_uri in graph.triples((scenario_uri, BEM.hasSimulationResult, None)):
        if isinstance(result_uri, URIRef):
            targets.add(result_uri)
            for _, _, metric_uri in graph.triples((result_uri, BEM.hasMetric, None)):
                if isinstance(metric_uri, URIRef):
                    targets.add(metric_uri)

    default_result_uri = SB[f"SimulationResult_{safe_id(label)}"]
    if (default_result_uri, None, None) in graph:
        targets.add(default_result_uri)

    for target in targets:
        for triple in list(graph.triples((target, None, None))):
            graph.remove(triple)
            removed += 1
        for triple in list(graph.triples((None, None, target))):
            graph.remove(triple)
            removed += 1
    return removed


def add_result_metric(
    graph: Graph,
    result_uri: URIRef,
    label: str,
    metric_suffix: str,
    *,
    metric_name: str,
    unit: str,
    value: float,
) -> URIRef:
    metric_uri = SB[f"ResultMetric_{safe_id(label)}_{metric_suffix}"]
    graph.add((result_uri, BEM.hasMetric, metric_uri))
    graph.add((metric_uri, RDF.type, BEM.ResultMetric))
    graph.add((metric_uri, RDFS.label, Literal(f"{label} {metric_name}")))
    graph.add((metric_uri, BEM.metricName, Literal(metric_name)))
    graph.add((metric_uri, BEM.metricUnit, Literal(unit)))
    graph.add((metric_uri, BEM.metricValue, Literal(value, datatype=XSD.double)))
    return metric_uri


def upsert_sqlite_entities(
    db_path: Path,
    *,
    scenario_id: str,
    scenario_uri: str,
    scenario_label: str,
    model_id: str,
    model_uri: str,
    model_path: str,
    weather_id: str | None,
    run_id: str,
    run_uri: str,
    sql_path: str,
    idf_path: str,
    started_at: str,
    finished_at: str,
    annual_electricity_kwh: float,
    annual_gas_nm3: float,
    peak_cooling_w: float | None,
    peak_heating_w: float | None,
    monthly_rows: list[tuple[str, str, float, str]],
    zone_rows: list[tuple[str, str, str, float, str]],
    surface_rows: list[tuple[str, str, float, str]],
) -> None:
    initialize_schema(db_path, with_seed=True)
    with sqlite3.connect(db_path) as con:
        cur = con.cursor()
        cur.execute("PRAGMA foreign_keys = ON")

        if weather_id is None:
            weather_row = cur.execute(
                "SELECT weather_id FROM weather_locations ORDER BY weather_id LIMIT 1"
            ).fetchone()
            weather_id = weather_row[0] if weather_row else "seongnam_epw"

        # model_uri로 기존 model_id를 먼저 찾아서 FK 충돌 방지
        existing_model = cur.execute(
            "SELECT model_id FROM energy_models WHERE model_uri = ?", (model_uri,)
        ).fetchone()
        if existing_model:
            model_id = existing_model[0]
        else:
            cur.execute(
                "INSERT OR IGNORE INTO energy_models (model_id, building_id, model_uri, model_type, model_path) VALUES (?, ?, ?, ?, ?)",
                (model_id, "testbuilding", model_uri, "OpenStudioModel", model_path),
            )
        cur.execute(
            """
            INSERT INTO scenarios (scenario_id, model_id, weather_id, scenario_uri, scenario_label, scenario_group, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scenario_id) DO UPDATE SET
              model_id = excluded.model_id,
              weather_id = excluded.weather_id,
              scenario_uri = excluded.scenario_uri,
              scenario_label = excluded.scenario_label,
              scenario_group = excluded.scenario_group,
              status = excluded.status
            """,
            (scenario_id, model_id, weather_id, scenario_uri, scenario_label, "simulation", "completed"),
        )
        cur.execute(
            """
            INSERT INTO simulation_runs (run_id, scenario_id, run_uri, sql_path, idf_path, started_at, finished_at, run_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
              scenario_id = excluded.scenario_id,
              run_uri = excluded.run_uri,
              sql_path = excluded.sql_path,
              idf_path = excluded.idf_path,
              started_at = excluded.started_at,
              finished_at = excluded.finished_at,
              run_status = excluded.run_status
            """,
            (run_id, scenario_id, run_uri, sql_path, idf_path, started_at, finished_at, "completed"),
        )

        for table in ("monthly_results", "zone_loads", "surface_solar", "result_metrics"):
            cur.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))

        cur.executemany(
            "INSERT INTO monthly_results (run_id, end_use, month, value, unit) VALUES (?, ?, ?, ?, ?)",
            [(run_id, end_use, month, value, unit) for end_use, month, value, unit in monthly_rows],
        )
        cur.executemany(
            "INSERT INTO zone_loads (run_id, zone_name, load_type, period, value, unit) VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, zone_name, load_type, period, value, unit) for zone_name, load_type, period, value, unit in zone_rows],
        )
        cur.executemany(
            "INSERT INTO surface_solar (run_id, surface_name, period, value, unit) VALUES (?, ?, ?, ?, ?)",
            [(run_id, surface_name, period, value, unit) for surface_name, period, value, unit in surface_rows],
        )

        metric_rows = [
            (f"{run_id}_annual_electricity", run_id, None, "annual_electricity", "facility", "kWh", annual_electricity_kwh),
            (f"{run_id}_annual_gas", run_id, None, "annual_gas", "facility", "Nm3", annual_gas_nm3),
        ]
        if peak_cooling_w is not None:
            metric_rows.append((f"{run_id}_peak_cooling", run_id, None, "peak_cooling_design_load", "facility", "W", peak_cooling_w))
        if peak_heating_w is not None:
            metric_rows.append((f"{run_id}_peak_heating", run_id, None, "peak_heating_design_load", "facility", "W", peak_heating_w))
        cur.executemany(
            """
            INSERT INTO result_metrics (metric_id, run_id, metric_uri, metric_name, metric_scope, metric_unit, metric_value)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            metric_rows,
        )
        con.commit()


def main() -> None:
    args = parse_args()

    if not args.sql.exists():
        raise FileNotFoundError(f"SQL 파일이 없습니다: {args.sql}")
    if not args.ttl.exists():
        raise FileNotFoundError(f"TTL 파일이 없습니다: {args.ttl}")

    graph = Graph()
    graph.parse(args.ttl, format="turtle")
    bind_namespaces(graph)

    building_uri = get_primary_building(graph)
    weather_uri = get_weather_location(graph, args.epw)
    model_uri = ensure_model(graph, building_uri, args.label, args.model_path)
    scenario_uri = ensure_scenario(graph, model_uri, args.label, weather_uri)
    removed = remove_prior_results(graph, scenario_uri, args.label)

    run_finished = datetime.now(timezone.utc)
    run_started = run_finished
    result_uri = SB[f"SimulationResult_{safe_id(args.label)}"]
    graph.add((result_uri, RDF.type, BEM.SimulationResult))
    graph.set((result_uri, RDFS.label, Literal(f"{args.label} Simulation Result")))
    graph.set((result_uri, BEM.runTimestamp, Literal(run_finished.isoformat(), datatype=XSD.dateTime)))
    graph.set((result_uri, BEM.sqlFilePath, Literal(str(args.sql))))
    graph.set((result_uri, BEM.generatedFromModel, model_uri))
    graph.add((scenario_uri, BEM.hasSimulationResult, result_uri))

    conn = sqlite3.connect(str(args.sql))
    try:
        cur = conn.cursor()
        electricity_j = fetch_monthly_joules(cur, ELECTRICITY_REPORT)
        gas_j = fetch_monthly_joules(cur, GAS_REPORT)
        zone_design_loads = fetch_zone_design_loads(cur)
        surface_solar = fetch_annual_surface_incident_solar(cur)
    finally:
        conn.close()

    annual_electricity_kwh = sum(electricity_j[m] for m in MONTHS) / JOULES_PER_KWH
    annual_gas_nm3 = sum(gas_j[m] for m in MONTHS) / (args.gas_mj_per_nm3 * 1_000_000.0)
    peak_cooling_w = max((payload.get("cooling_w", 0.0) for payload in zone_design_loads.values()), default=0.0)
    peak_heating_w = max((payload.get("heating_w", 0.0) for payload in zone_design_loads.values()), default=0.0)

    add_result_metric(
        graph,
        result_uri,
        args.label,
        "annual_electricity",
        metric_name="annual electricity",
        unit="kWh",
        value=annual_electricity_kwh,
    )
    add_result_metric(
        graph,
        result_uri,
        args.label,
        "annual_gas",
        metric_name="annual gas",
        unit="Nm3",
        value=annual_gas_nm3,
    )
    if peak_cooling_w > 0:
        add_result_metric(
            graph,
            result_uri,
            args.label,
            "peak_cooling",
            metric_name="peak cooling design load",
            unit="W",
            value=peak_cooling_w,
        )
    if peak_heating_w > 0:
        add_result_metric(
            graph,
            result_uri,
            args.label,
            "peak_heating",
            metric_name="peak heating design load",
            unit="W",
            value=peak_heating_w,
        )

    monthly_rows: list[tuple[str, str, float, str]] = []
    for month in MONTHS:
        monthly_rows.append(("electricity", month, electricity_j[month] / JOULES_PER_KWH, "kWh"))
        monthly_rows.append(("gas", month, gas_j[month] / (args.gas_mj_per_nm3 * 1_000_000.0), "Nm3"))

    zone_rows: list[tuple[str, str, str, float, str]] = []
    for zone_name, payload in sorted(zone_design_loads.items()):
        if "cooling_w" in payload:
            zone_rows.append((zone_name, "cooling", "DesignDay", payload["cooling_w"], "W"))
        if "heating_w" in payload:
            zone_rows.append((zone_name, "heating", "DesignDay", payload["heating_w"], "W"))

    surface_rows: list[tuple[str, str, float, str]] = []
    for surface_name, value in sorted(surface_solar.items()):
        surface_rows.append((surface_name, "Annual", value, "-"))

    output = args.output_ttl or args.ttl
    graph.serialize(destination=str(output), format="turtle")

    sqlite_written = False
    if not args.skip_sqlite:
        model_path = args.model_path or str(Path(args.sql).parent.parent.parent / f"{Path(args.sql).parent.parent.name}.osm")
        model_id = safe_id(args.label)
        weather_id = "seongnam_epw" if weather_uri is not None else None
        run_id = safe_id(args.label)
        upsert_sqlite_entities(
            args.warehouse_db,
            scenario_id=args.label,
            scenario_uri=str(scenario_uri),
            scenario_label=args.label,
            model_id=model_id,
            model_uri=str(model_uri),
            model_path=model_path,
            weather_id=weather_id,
            run_id=run_id,
            run_uri=str(result_uri),
            sql_path=str(args.sql),
            idf_path=str(args.sql.with_name("in.idf")),
            started_at=run_started.isoformat(),
            finished_at=run_finished.isoformat(),
            annual_electricity_kwh=annual_electricity_kwh,
            annual_gas_nm3=annual_gas_nm3,
            peak_cooling_w=peak_cooling_w if peak_cooling_w > 0 else None,
            peak_heating_w=peak_heating_w if peak_heating_w > 0 else None,
            monthly_rows=monthly_rows,
            zone_rows=zone_rows,
            surface_rows=surface_rows,
        )
        sqlite_written = True

    print(f"입력 SQL: {args.sql}")
    print(f"입력 TTL: {args.ttl}")
    print(f"시나리오 라벨: {args.label}")
    print(f"기존 결과 제거(triple): {removed}")
    print(f"연간 전력(kWh): {annual_electricity_kwh:.3f}")
    print(f"연간 가스(Nm3): {annual_gas_nm3:.3f}")
    print(f"zone design load row 수: {len(zone_rows)}")
    print(f"surface solar row 수: {len(surface_rows)}")
    print(f"출력 TTL: {output}")
    print(f"SQLite 적재: {'예' if sqlite_written else '아니오'}")
    if sqlite_written:
        print(f"SQLite DB: {args.warehouse_db}")


if __name__ == "__main__":
    main()
