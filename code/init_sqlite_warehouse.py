from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DEFAULT_DB = PROJECT_DIR / "warehouse" / "building_context.db"


DDL_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS sites (
        site_id TEXT PRIMARY KEY,
        site_uri TEXT NOT NULL UNIQUE,
        label TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS buildings (
        building_id TEXT PRIMARY KEY,
        site_id TEXT NOT NULL,
        building_uri TEXT NOT NULL UNIQUE,
        brick_uri TEXT,
        bot_uri TEXT,
        label TEXT NOT NULL,
        FOREIGN KEY (site_id) REFERENCES sites(site_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS weather_locations (
        weather_id TEXT PRIMARY KEY,
        site_id TEXT NOT NULL,
        weather_uri TEXT NOT NULL UNIQUE,
        city TEXT,
        country TEXT,
        latitude REAL,
        longitude REAL,
        elevation_m REAL,
        timezone TEXT,
        epw_path TEXT,
        FOREIGN KEY (site_id) REFERENCES sites(site_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS energy_models (
        model_id TEXT PRIMARY KEY,
        building_id TEXT NOT NULL,
        model_uri TEXT UNIQUE,
        model_type TEXT NOT NULL,
        model_path TEXT,
        osm_version TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (building_id) REFERENCES buildings(building_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS scenarios (
        scenario_id TEXT PRIMARY KEY,
        model_id TEXT NOT NULL,
        weather_id TEXT NOT NULL,
        scenario_uri TEXT UNIQUE,
        scenario_label TEXT NOT NULL,
        scenario_group TEXT,
        status TEXT NOT NULL DEFAULT 'seed',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (model_id) REFERENCES energy_models(model_id),
        FOREIGN KEY (weather_id) REFERENCES weather_locations(weather_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS geometric_profiles (
        geometry_id TEXT PRIMARY KEY,
        geometry_uri TEXT UNIQUE,
        coordinate_system TEXT,
        units TEXT,
        vertex_coordinates TEXT,
        normal_vector TEXT,
        bbox_min TEXT,
        bbox_max TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS optical_profiles (
        optical_profile_id TEXT PRIMARY KEY,
        optical_profile_uri TEXT UNIQUE,
        material_name TEXT,
        solar_reflectance REAL,
        visible_reflectance REAL,
        thermal_absorptance REAL,
        transmittance REAL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS context_elements (
        context_element_id TEXT PRIMARY KEY,
        site_id TEXT NOT NULL,
        context_uri TEXT UNIQUE,
        stable_id TEXT UNIQUE,
        element_type TEXT NOT NULL,
        category TEXT,
        source_system TEXT,
        affects_building_id TEXT,
        FOREIGN KEY (site_id) REFERENCES sites(site_id),
        FOREIGN KEY (affects_building_id) REFERENCES buildings(building_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS context_surfaces (
        context_surface_id TEXT PRIMARY KEY,
        context_element_id TEXT NOT NULL,
        geometry_id TEXT,
        optical_profile_id TEXT,
        surface_role TEXT,
        gross_area_m2 REAL,
        FOREIGN KEY (context_element_id) REFERENCES context_elements(context_element_id),
        FOREIGN KEY (geometry_id) REFERENCES geometric_profiles(geometry_id),
        FOREIGN KEY (optical_profile_id) REFERENCES optical_profiles(optical_profile_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS opening_elements (
        opening_id TEXT PRIMARY KEY,
        opening_uri TEXT UNIQUE,
        host_surface_id TEXT NOT NULL,
        opening_type TEXT,
        geometry_id TEXT,
        FOREIGN KEY (host_surface_id) REFERENCES context_surfaces(context_surface_id),
        FOREIGN KEY (geometry_id) REFERENCES geometric_profiles(geometry_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS shading_mappings (
        mapping_id TEXT PRIMARY KEY,
        mapping_uri TEXT UNIQUE,
        scenario_id TEXT NOT NULL,
        context_surface_id TEXT NOT NULL,
        model_id TEXT NOT NULL,
        osm_object_type TEXT,
        osm_object_name TEXT,
        osm_handle TEXT,
        construction_name TEXT,
        schedule_name TEXT,
        mapping_status TEXT DEFAULT 'pending',
        FOREIGN KEY (scenario_id) REFERENCES scenarios(scenario_id),
        FOREIGN KEY (context_surface_id) REFERENCES context_surfaces(context_surface_id),
        FOREIGN KEY (model_id) REFERENCES energy_models(model_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS simulation_runs (
        run_id TEXT PRIMARY KEY,
        scenario_id TEXT NOT NULL,
        run_uri TEXT UNIQUE,
        sql_path TEXT,
        idf_path TEXT,
        started_at TEXT,
        finished_at TEXT,
        run_status TEXT NOT NULL DEFAULT 'pending',
        FOREIGN KEY (scenario_id) REFERENCES scenarios(scenario_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS result_metrics (
        metric_id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        metric_uri TEXT UNIQUE,
        metric_name TEXT NOT NULL,
        metric_scope TEXT,
        metric_unit TEXT,
        metric_value REAL,
        FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS monthly_results (
        run_id TEXT NOT NULL,
        end_use TEXT NOT NULL,
        month TEXT NOT NULL,
        value REAL NOT NULL,
        unit TEXT NOT NULL,
        PRIMARY KEY (run_id, end_use, month),
        FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS zone_loads (
        run_id TEXT NOT NULL,
        zone_name TEXT NOT NULL,
        load_type TEXT NOT NULL,
        period TEXT NOT NULL,
        value REAL NOT NULL,
        unit TEXT NOT NULL,
        PRIMARY KEY (run_id, zone_name, load_type, period),
        FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS surface_solar (
        run_id TEXT NOT NULL,
        surface_name TEXT NOT NULL,
        period TEXT NOT NULL,
        value REAL NOT NULL,
        unit TEXT NOT NULL,
        PRIMARY KEY (run_id, surface_name, period),
        FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_buildings_site_id ON buildings(site_id)",
    "CREATE INDEX IF NOT EXISTS idx_weather_site_id ON weather_locations(site_id)",
    "CREATE INDEX IF NOT EXISTS idx_models_building_id ON energy_models(building_id)",
    "CREATE INDEX IF NOT EXISTS idx_scenarios_model_id ON scenarios(model_id)",
    "CREATE INDEX IF NOT EXISTS idx_scenarios_weather_id ON scenarios(weather_id)",
    "CREATE INDEX IF NOT EXISTS idx_context_elements_site_id ON context_elements(site_id)",
    "CREATE INDEX IF NOT EXISTS idx_context_surfaces_element_id ON context_surfaces(context_element_id)",
    "CREATE INDEX IF NOT EXISTS idx_shading_mappings_scenario_id ON shading_mappings(scenario_id)",
    "CREATE INDEX IF NOT EXISTS idx_shading_mappings_surface_id ON shading_mappings(context_surface_id)",
    "CREATE INDEX IF NOT EXISTS idx_simulation_runs_scenario_id ON simulation_runs(scenario_id)",
]


SEED_STATEMENTS = [
    (
        """
        INSERT OR IGNORE INTO sites (site_id, site_uri, label)
        VALUES (?, ?, ?)
        """,
        ("testbuilding_site", "urn:ontology:testbuilding#SampleSite", "TestBuilding Site"),
    ),
    (
        """
        INSERT OR IGNORE INTO buildings (
            building_id, site_id, building_uri, brick_uri, bot_uri, label
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "testbuilding",
            "testbuilding_site",
            "urn:ontology:testbuilding#TestBuilding",
            "https://brickschema.org/schema/Brick#Building",
            "https://w3id.org/bot#Building",
            "TestBuilding",
        ),
    ),
    (
        """
        INSERT OR IGNORE INTO weather_locations (
            weather_id, site_id, weather_uri, city, country, latitude, longitude,
            elevation_m, timezone, epw_path
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "seongnam_epw",
            "testbuilding_site",
            "urn:ontology:testbuilding#SeongnamWeather",
            "Seongnam",
            "Republic of Korea",
            37.42,
            127.12,
            17.0,
            "Asia/Seoul",
            "KOR_KG_Seoul-Seongnam.AP.471110_TMYx.2011-2025.epw",
        ),
    ),
    (
        """
        INSERT OR IGNORE INTO energy_models (
            model_id, building_id, model_uri, model_type, model_path
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            "baseline_osm",
            "testbuilding",
            "urn:ontology:testbuilding#BaselineOpenStudioModel",
            "OpenStudioModel",
            "osm/baseline_no_context.osm",
        ),
    ),
    (
        """
        INSERT OR IGNORE INTO scenarios (
            scenario_id, model_id, weather_id, scenario_uri, scenario_label, scenario_group, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "baseline_no_context",
            "baseline_osm",
            "seongnam_epw",
            "urn:ontology:testbuilding#BaselineScenario",
            "baseline_no_context",
            "seed",
            "seed",
        ),
    ),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ontology/OSM/simulation 연결용 SQLite warehouse를 초기화합니다."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help="생성할 SQLite DB 경로",
    )
    parser.add_argument(
        "--no-seed",
        action="store_true",
        help="기본 site/building/weather/model/scenario seed를 넣지 않습니다.",
    )
    return parser.parse_args()


def initialize_schema(db_path: Path, with_seed: bool) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.execute("PRAGMA foreign_keys = ON")
        for ddl in DDL_STATEMENTS:
            con.execute(ddl)
        if with_seed:
            for statement, params in SEED_STATEMENTS:
                con.execute(statement, params)
        con.commit()


def main() -> None:
    args = parse_args()
    initialize_schema(args.db, with_seed=not args.no_seed)
    print(f"SQLite warehouse initialized: {args.db}")


if __name__ == "__main__":
    main()
