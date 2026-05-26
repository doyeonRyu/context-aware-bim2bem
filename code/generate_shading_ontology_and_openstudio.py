# contexts_delta.json을 바탕으로 Brick 확장 TTL 온톨로지와 OpenStudio용 변수 JSON을 동시에 생성
# 광학 4종(solar_reflectance / visible_reflectance / thermal_absorptance / transmittance)을
# element 단위 입력으로 받아 처리. element.optical 미지정 시 material_name 프리셋 폴백.
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
# revit/contexts_delta.json 우선, 없으면 프로젝트 루트, 마지막으로 results/ 폴백
_REVIT_JSON = PROJECT_DIR / "revit" / "contexts_delta.json"
_ROOT_JSON = PROJECT_DIR / "contexts_delta.json"
_RESULTS_JSON = PROJECT_DIR / "results" / "contexts_delta.json"
if _REVIT_JSON.exists():
    INPUT_JSON = _REVIT_JSON
elif _ROOT_JSON.exists():
    INPUT_JSON = _ROOT_JSON
else:
    INPUT_JSON = _RESULTS_JSON
OUTPUT_TTL = PROJECT_DIR / "results" / "testbuilding_brick_extension.ttl"
OUTPUT_ONTOLOGY_TTL = PROJECT_DIR / "ontology" / "testbuilding_brick_extension.ttl"
OUTPUT_OPENSTUDIO_JSON = PROJECT_DIR / "results" / "openstudio_shading_variables.json"
SCHEMA_TTL = PROJECT_DIR / "ontology" / "integrated_building_context_schema.ttl"


OPTICAL_KEYS = (
    "solar_reflectance",
    "visible_reflectance",
    "thermal_absorptance",
    "transmittance",
)

BRICK = Namespace("https://brickschema.org/schema/Brick#")
BOT = Namespace("https://w3id.org/bot#")
IBE = Namespace("urn:ontology:ibe#")
BEM = Namespace("urn:ontology:bem#")
SB = Namespace("urn:ontology:testbuilding#")


def load_json(json_path: Path) -> dict[str, object]:
    with json_path.open(encoding="utf-8") as handle:
        return json.load(handle)


def safe_identifier(value: str) -> str:
    cleaned = []
    for char in value:
        if char.isalnum():
            cleaned.append(char)
        else:
            cleaned.append("_")
    identifier = "".join(cleaned).strip("_")
    return identifier or "Unnamed"


def polygon_area(vertices: list[list[float]]) -> float:
    if len(vertices) < 3:
        return 0.0
    area_x = 0.0
    area_y = 0.0
    area_z = 0.0
    for current, nxt in zip(vertices, vertices[1:] + vertices[:1]):
        area_x += current[1] * nxt[2] - current[2] * nxt[1]
        area_y += current[2] * nxt[0] - current[0] * nxt[2]
        area_z += current[0] * nxt[1] - current[1] * nxt[0]
    return 0.5 * math.sqrt(area_x**2 + area_y**2 + area_z**2)


def polygon_normal(vertices: list[list[float]]) -> tuple[float, float, float]:
    if len(vertices) < 3:
        return (0.0, 0.0, 0.0)
    nx = 0.0
    ny = 0.0
    nz = 0.0
    for current, nxt in zip(vertices, vertices[1:] + vertices[:1]):
        nx += (current[1] - nxt[1]) * (current[2] + nxt[2])
        ny += (current[2] - nxt[2]) * (current[0] + nxt[0])
        nz += (current[0] - nxt[0]) * (current[1] + nxt[1])
    magnitude = math.sqrt(nx**2 + ny**2 + nz**2)
    if magnitude == 0:
        return (0.0, 0.0, 0.0)
    return (nx / magnitude, ny / magnitude, nz / magnitude)


def centroid(vertices: list[list[float]]) -> tuple[float, float, float]:
    if not vertices:
        return (0.0, 0.0, 0.0)
    count = len(vertices)
    return (
        sum(vertex[0] for vertex in vertices) / count,
        sum(vertex[1] for vertex in vertices) / count,
        sum(vertex[2] for vertex in vertices) / count,
    )


def format_vector(values: tuple[float, float, float]) -> str:
    return f"({values[0]:.6f}, {values[1]:.6f}, {values[2]:.6f})"


def format_vertices(vertices: list[list[float]]) -> str:
    return ";".join(f"({x:.6f},{y:.6f},{z:.6f})" for x, y, z in vertices)


# 재질 이름별 광학·물성 프리셋 (context-json-exporter.md와 일치)
MATERIAL_PRESETS: dict[str, dict[str, object]] = {
    "brick": {
        "solar_reflectance": 0.3,
        "visible_reflectance": 0.3,
        "thermal_absorptance": 0.9,
        "transmittance": 0.0,
        "thickness_m": 0.1,
        "conductivity_w_per_mk": 0.72,
        "density_kg_per_m3": 1920.0,
        "specific_heat_j_per_kgk": 840.0,
        "roughness": "Rough",
    },
    "concrete": {
        "solar_reflectance": 0.2,
        "visible_reflectance": 0.2,
        "thermal_absorptance": 0.9,
        "transmittance": 0.0,
        "thickness_m": 0.2,
        "conductivity_w_per_mk": 1.95,
        "density_kg_per_m3": 2240.0,
        "specific_heat_j_per_kgk": 900.0,
        "roughness": "MediumRough",
    },
    "glass curtain wall": {
        "solar_reflectance": 0.1,
        "visible_reflectance": 0.1,
        "thermal_absorptance": 0.84,
        "transmittance": 0.4,
        "thickness_m": 0.006,
        "conductivity_w_per_mk": 1.0,
        "density_kg_per_m3": 2500.0,
        "specific_heat_j_per_kgk": 840.0,
        "roughness": "Smooth",
    },
    "glass": {
        "solar_reflectance": 0.08,
        "visible_reflectance": 0.08,
        "thermal_absorptance": 0.84,
        "transmittance": 0.78,
        "thickness_m": 0.006,
        "conductivity_w_per_mk": 1.0,
        "density_kg_per_m3": 2500.0,
        "specific_heat_j_per_kgk": 840.0,
        "roughness": "Smooth",
    },
    "white paint": {
        "solar_reflectance": 0.6,
        "visible_reflectance": 0.7,
        "thermal_absorptance": 0.9,
        "transmittance": 0.0,
        "thickness_m": 0.1,
        "conductivity_w_per_mk": 1.0,
        "density_kg_per_m3": 1000.0,
        "specific_heat_j_per_kgk": 1000.0,
        "roughness": "Smooth",
    },
    "vegetation": {
        "solar_reflectance": 0.25,
        "visible_reflectance": 0.25,
        "thermal_absorptance": 0.95,
        "transmittance": 0.3,
        "thickness_m": 0.1,
        "conductivity_w_per_mk": 0.35,
        "density_kg_per_m3": 1100.0,
        "specific_heat_j_per_kgk": 1200.0,
        "roughness": "Rough",
    },
}

GENERIC_PRESET: dict[str, object] = {
    "solar_reflectance": 0.3,
    "visible_reflectance": 0.3,
    "thermal_absorptance": 0.9,
    "transmittance": 0.0,
    "thickness_m": 0.1,
    "conductivity_w_per_mk": 1.0,
    "density_kg_per_m3": 1000.0,
    "specific_heat_j_per_kgk": 1000.0,
    "roughness": "MediumRough",
}


def material_preset(material_name: str) -> dict[str, object]:
    key = material_name.strip().lower()
    if key in MATERIAL_PRESETS:
        return dict(MATERIAL_PRESETS[key])
    return dict(GENERIC_PRESET)


def merge_optical(preset: dict[str, object], override: dict[str, object] | None) -> dict[str, object]:
    merged = dict(preset)
    if not override:
        return merged
    for key in OPTICAL_KEYS:
        if key in override and override[key] is not None:
            merged[key] = float(override[key])
    return merged


def absorptance_from_reflectance(reflectance: float) -> float:
    return max(0.0, min(1.0, 1.0 - float(reflectance)))


def optical_signature(material_name: str, props: dict[str, object]) -> str:
    parts = [safe_identifier(material_name)]
    for key in OPTICAL_KEYS:
        parts.append(f"{float(props[key]):.4f}")
    return "_".join(parts)


def build_groups(elements: list[dict[str, object]]) -> dict[str, dict[str, object]]:
    """element를 (material, optical) 시그니처로 그룹핑하여 dedup된 material/construction/optics 노드 생성."""
    groups: dict[str, dict[str, object]] = {}
    for element in elements:
        material_name = str(element["material_name"])
        preset = material_preset(material_name)
        optical_override = element.get("optical")
        if isinstance(optical_override, dict):
            override = optical_override
        else:
            override = {key: element[key] for key in OPTICAL_KEYS if key in element}
        merged = merge_optical(preset, override)
        signature = optical_signature(material_name, merged)
        transmits_light = bool(element.get("transmits_light", False))
        if signature not in groups:
            groups[signature] = {
                "signature": signature,
                "material_name": material_name,
                "optical": {key: float(merged[key]) for key in OPTICAL_KEYS},
                "props": merged,
                "transmits_light": transmits_light,
                "elements": [],
            }
        else:
            # 그룹 내 하나라도 transmits_light=true이면 그룹 플래그도 true
            if transmits_light:
                groups[signature]["transmits_light"] = True
        groups[signature]["elements"].append(element)
        element["_group_signature"] = signature
    return groups


def create_seed_graph() -> Graph:
    graph = Graph()
    graph.bind("brick", BRICK)
    graph.bind("bot", BOT)
    graph.bind("ibe", IBE)
    graph.bind("bem", BEM)
    graph.bind("sb", SB)
    graph.bind("owl", OWL)
    graph.bind("rdfs", RDFS)
    graph.bind("xsd", XSD)

    ontology_uri = SB.TestBuildingKnowledgeGraph
    sample_site = SB.SampleSite
    sample_building = SB.TestBuilding
    weather = SB.SeongnamWeather
    model = SB.BaselineOpenStudioModel
    scenario = SB.BaselineScenario

    graph.add((ontology_uri, RDF.type, OWL.Ontology))
    graph.add((ontology_uri, RDFS.label, Literal("TestBuilding Knowledge Graph Seed", lang="en")))
    graph.add((
        ontology_uri,
        RDFS.comment,
        Literal(
            "Seed instance graph aligned to Brick, BOT, IBE, and BEM. Context surfaces and simulation results are added later.",
            lang="en",
        ),
    ))
    graph.add((ontology_uri, OWL.imports, URIRef("https://brickschema.org/schema/Brick")))
    graph.add((ontology_uri, OWL.imports, URIRef("https://w3id.org/bot")))
    graph.add((ontology_uri, OWL.imports, URIRef("urn:ontology:ibe")))
    graph.add((ontology_uri, OWL.imports, URIRef("urn:ontology:bem")))

    graph.add((sample_site, RDF.type, BOT.Site))
    graph.add((sample_site, RDFS.label, Literal("TestBuilding Site", lang="en")))
    graph.add((sample_site, BOT.hasBuilding, sample_building))
    graph.add((sample_site, IBE.hasWeatherLocation, weather))

    graph.add((sample_building, RDF.type, BRICK.Building))
    graph.add((sample_building, RDF.type, BOT.Building))
    graph.add((sample_building, RDFS.label, Literal("TestBuilding", lang="en")))
    graph.add((sample_building, BEM.hasEnergyModel, model))

    graph.add((weather, RDF.type, IBE.WeatherLocation))
    graph.add((weather, RDFS.label, Literal("Seongnam Weather Location", lang="en")))
    graph.add((weather, IBE.cityName, Literal("Seongnam")))
    graph.add((weather, IBE.countryName, Literal("Republic of Korea")))
    graph.add((weather, IBE.latitude, Literal(37.42, datatype=XSD.double)))
    graph.add((weather, IBE.longitude, Literal(127.12, datatype=XSD.double)))
    graph.add((weather, IBE.elevation, Literal(17.0, datatype=XSD.double)))
    graph.add((weather, IBE.timeZone, Literal("Asia/Seoul")))
    graph.add((weather, IBE.epwFilePath, Literal("KOR_KG_Seoul-Seongnam.AP.471110_TMYx.2011-2025.epw")))

    graph.add((model, RDF.type, BEM.OpenStudioModel))
    graph.add((model, RDFS.label, Literal("Baseline OpenStudio Model", lang="en")))
    graph.add((model, BEM.modelPath, Literal("osm/baseline_no_context.osm")))
    graph.add((model, BEM.representsBuilding, sample_building))
    graph.add((model, BEM.hasSimulationScenario, scenario))

    graph.add((scenario, RDF.type, BEM.SimulationScenario))
    graph.add((scenario, RDFS.label, Literal("Baseline Scenario", lang="en")))
    graph.add((scenario, BEM.scenarioLabel, Literal("baseline_no_context")))
    graph.add((scenario, BEM.usesWeatherLocation, weather))
    return graph


def build_graph(payload: dict[str, object], groups: dict[str, dict[str, object]]) -> Graph:
    target_building_id = payload["target_building_id"]
    coordinate_system = payload["coordinate_system"]
    units = payload["units"]
    elements = payload["elements"]
    graph = create_seed_graph()
    target_site = SB.SampleSite
    target_building = SB[safe_identifier(target_building_id)]
    model_uri = SB.BaselineOpenStudioModel

    graph.add((target_building, RDF.type, BRICK.Building))
    graph.add((target_building, RDF.type, BOT.Building))
    graph.add((target_building, RDFS.label, Literal(target_building_id)))
    graph.add((target_site, BOT.hasBuilding, target_building))
    graph.add((target_building, BEM.hasEnergyModel, model_uri))

    for signature, group in groups.items():
        group_key = safe_identifier(signature)
        material_name = str(group["material_name"])
        optical = group["optical"]
        props = group["props"]
        optical_uri = SB[f"OpticalProfile_{group_key}"]
        construction_uri = SB[f"ShadingConstruction_{group_key}"]
        graph.add((optical_uri, RDF.type, IBE.MaterialOpticalProfile))
        graph.add((optical_uri, RDFS.label, Literal(f"{material_name} optical profile")))
        graph.add((optical_uri, IBE.materialName, Literal(material_name)))
        graph.add((optical_uri, IBE.solarReflectance, Literal(float(optical["solar_reflectance"]), datatype=XSD.double)))
        graph.add((optical_uri, IBE.visibleReflectance, Literal(float(optical["visible_reflectance"]), datatype=XSD.double)))
        graph.add((optical_uri, IBE.thermalAbsorptance, Literal(float(optical["thermal_absorptance"]), datatype=XSD.double)))
        graph.add((optical_uri, IBE.transmittance, Literal(float(optical["transmittance"]), datatype=XSD.double)))

        graph.add((construction_uri, RDF.type, BEM.ShadingConstruction))
        graph.add((construction_uri, RDFS.label, Literal(f"{material_name} shading construction")))
        graph.add((construction_uri, BEM.constructionName, Literal(f"{safe_identifier(material_name)}_Shade_Construction_{group_key}")))

        transmittance = float(optical["transmittance"])
        if transmittance > 0:
            schedule_uri = SB[f"TransmittanceSchedule_{group_key}"]
            schedule_name = f"{safe_identifier(material_name)}_Trans_{group_key}"
            graph.add((schedule_uri, RDF.type, BEM.TransmittanceSchedule))
            graph.add((schedule_uri, RDFS.label, Literal(f"{material_name} transmittance schedule")))
            graph.add((schedule_uri, BEM.scheduleName, Literal(schedule_name)))
            group["schedule_uri"] = schedule_uri

    for element in elements:
        stable_id = str(element["stable_id"])
        element_id = str(element["element_id"])
        display_name = str(element.get("display_name", stable_id))
        semantic_type = str(element["semantic_type"])
        shading_surface_type = str(element["shading_surface_type"])
        material_name = str(element["material_name"])
        vertices = element["vertices"]
        signature = element["_group_signature"]
        group_key = safe_identifier(signature)

        area = polygon_area(vertices)
        normal = polygon_normal(vertices)
        center = centroid(vertices)
        stable_key = safe_identifier(stable_id)
        context_uri = SB[f"ContextSurface_{stable_key}"]
        geometry_uri = SB[f"Geometry_{stable_key}"]
        mapping_uri = SB[f"ShadingMapping_{stable_key}"]
        optical_uri = SB[f"OpticalProfile_{group_key}"]
        construction_uri = SB[f"ShadingConstruction_{group_key}"]

        graph.add((context_uri, RDF.type, IBE.ContextSurface))
        graph.add((context_uri, RDFS.label, Literal(display_name)))
        graph.add((context_uri, IBE.stableId, Literal(stable_id)))
        graph.add((context_uri, IBE.sourceSystem, Literal("Revit-MCP")))
        graph.add((context_uri, IBE.contextCategory, Literal(semantic_type)))
        graph.add((context_uri, IBE.surfaceRole, Literal(shading_surface_type)))
        graph.add((context_uri, IBE.hasGeometry, geometry_uri))
        graph.add((context_uri, IBE.hasOpticalProfile, optical_uri))
        graph.add((context_uri, IBE.affectsBuilding, target_building))
        graph.add((target_site, IBE.hasContextElement, context_uri))

        graph.add((geometry_uri, RDF.type, IBE.GeometricProfile))
        graph.add((geometry_uri, RDFS.label, Literal(f"{display_name} geometry")))
        graph.add((geometry_uri, IBE.coordinateSystem, Literal(str(coordinate_system))))
        graph.add((geometry_uri, IBE.units, Literal(str(units))))
        graph.add((geometry_uri, IBE.vertexCoordinates, Literal(format_vertices(vertices))))
        graph.add((geometry_uri, IBE.normalVector, Literal(format_vector(normal))))
        graph.add((geometry_uri, IBE.grossArea, Literal(area, datatype=XSD.double)))

        graph.add((mapping_uri, RDF.type, BEM.ShadingMapping))
        graph.add((mapping_uri, RDFS.label, Literal(f"{display_name} shading mapping")))
        graph.add((mapping_uri, BEM.derivedFromContextSurface, context_uri))
        graph.add((mapping_uri, BEM.usesShadingConstruction, construction_uri))
        graph.add((mapping_uri, BEM.osmObjectType, Literal("OS:ShadingSurface")))
        graph.add((mapping_uri, BEM.osmObjectName, Literal(display_name)))
        graph.add((mapping_uri, BEM.osmHandle, Literal(stable_id)))
        graph.add((model_uri, BEM.hasShadingMapping, mapping_uri))

        if groups[signature].get("schedule_uri") is not None:
            graph.add((mapping_uri, BEM.usesTransmittanceSchedule, groups[signature]["schedule_uri"]))

        if "window" in semantic_type.lower() or "door" in semantic_type.lower():
            opening_uri = SB[f"Opening_{stable_key}"]
            opening_type = "Door" if "door" in semantic_type.lower() else "Window"
            graph.add((opening_uri, RDF.type, IBE.OpeningElement))
            graph.add((opening_uri, RDFS.label, Literal(display_name)))
            graph.add((opening_uri, IBE.stableId, Literal(stable_id)))
            graph.add((opening_uri, IBE.openingType, Literal(opening_type)))
            graph.add((opening_uri, IBE.hostSurface, context_uri))
            graph.add((context_uri, IBE.hasOpeningElement, opening_uri))

    return graph


def serialize_graph(graph: Graph) -> str:
    return graph.serialize(format="turtle")


def build_openstudio_variables(
    payload: dict[str, object],
    groups: dict[str, dict[str, object]],
) -> dict[str, object]:
    coordinate_system = payload["coordinate_system"]
    units = payload["units"]
    target_building_id = payload["target_building_id"]
    elements = payload["elements"]

    materials: list[dict[str, object]] = []
    constructions: list[dict[str, object]] = []
    schedules: list[dict[str, object]] = []
    seen_schedules: set[str] = set()
    schedule_type_limits_name = "Fractional_0_1"
    materials_index: dict[str, str] = {}
    constructions_index: dict[str, str] = {}

    for signature, group in groups.items():
        group_key = safe_identifier(signature)
        material_name = str(group["material_name"])
        props = group["props"]
        optical = group["optical"]
        material_obj_name = f"{safe_identifier(material_name)}_Shade_Material_{group_key}"
        construction_obj_name = f"{safe_identifier(material_name)}_Shade_Construction_{group_key}"
        materials_index[signature] = material_obj_name
        constructions_index[signature] = construction_obj_name

        materials.append(
            {
                "name": material_obj_name,
                "object_type": "OS:StandardOpaqueMaterial",
                "roughness": props["roughness"],
                "thickness_m": float(props["thickness_m"]),
                "conductivity_w_per_mk": float(props["conductivity_w_per_mk"]),
                "density_kg_per_m3": float(props["density_kg_per_m3"]),
                "specific_heat_j_per_kgk": float(props["specific_heat_j_per_kgk"]),
                "thermal_absorptance": float(optical["thermal_absorptance"]),
                "solar_absorptance": absorptance_from_reflectance(optical["solar_reflectance"]),
                "visible_absorptance": absorptance_from_reflectance(optical["visible_reflectance"]),
            }
        )
        constructions.append(
            {
                "name": construction_obj_name,
                "material_layers": [material_obj_name],
            }
        )

        transmittance = float(optical["transmittance"])
        if transmittance > 0:
            schedule_name = f"{safe_identifier(material_name)}_Trans_{group_key}"
            if schedule_name not in seen_schedules:
                schedules.append(
                    {
                        "name": schedule_name,
                        "schedule_type_limits": schedule_type_limits_name,
                        "value": transmittance,
                    }
                )
                seen_schedules.add(schedule_name)
            group["schedule_name"] = schedule_name

    groups_by_type: dict[str, dict[str, object]] = {}
    shading_surfaces: list[dict[str, object]] = []

    for element in elements:
        stable_id = str(element["stable_id"])
        display_name = str(element.get("display_name", stable_id))
        shading_surface_type = str(element["shading_surface_type"])
        material_name = str(element["material_name"])
        signature = element["_group_signature"]
        vertices = element["vertices"]

        group_key_osm = f"{target_building_id}_{shading_surface_type}_Shading_Group"
        groups_by_type.setdefault(
            group_key_osm,
            {
                "name": group_key_osm,
                "shading_surface_type": shading_surface_type,
                "space_name": None,
                "direction_of_relative_north_deg": 0.0,
                "x_origin_m": 0.0,
                "y_origin_m": 0.0,
                "z_origin_m": 0.0,
                "shaded_object_name": target_building_id,
            },
        )

        group_data = groups[signature]
        shading_surfaces.append(
            {
                "stable_id": stable_id,
                "element_id": element["element_id"],
                "display_name": display_name,
                "semantic_type": element["semantic_type"],
                "shading_surface_type": shading_surface_type,
                "group_name": group_key_osm,
                "construction_name": constructions_index[signature],
                "material_name": material_name,
                "transmittance_schedule_name": group_data.get("schedule_name"),
                "transmittance": float(group_data["optical"]["transmittance"]),
                "coordinate_system": coordinate_system,
                "units": units,
                "vertices": vertices,
            }
        )

    return {
        "source_json": str(INPUT_JSON),
        "target_building_id": target_building_id,
        "coordinate_system": coordinate_system,
        "units": units,
        "schedule_type_limits": [
            {
                "name": schedule_type_limits_name,
                "lower_limit": 0.0,
                "upper_limit": 1.0,
                "numeric_type": "Continuous",
                "unit_type": "Dimensionless",
            }
        ] if schedules else [],
        "schedules": schedules,
        "shading_surface_groups": list(groups_by_type.values()),
        "materials": materials,
        "constructions": constructions,
        "shading_surfaces": shading_surfaces,
        "simulation_control": {
            "solar_distribution": "FullExteriorWithReflections",
        },
    }


def write_text(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="contexts_delta.json을 ontology(TTL)와 OpenStudio 변수 JSON으로 변환합니다."
    )
    parser.add_argument("--input-json", type=Path, default=INPUT_JSON)
    parser.add_argument("--output-ttl", type=Path, default=OUTPUT_TTL)
    parser.add_argument("--output-ontology-ttl", type=Path, default=OUTPUT_ONTOLOGY_TTL,
                        help="ontology/ 디렉토리에도 동일 TTL을 저장 (single source of truth 유지)")
    parser.add_argument("--output-openstudio-json", type=Path, default=OUTPUT_OPENSTUDIO_JSON)
    return parser.parse_args()


def normalize_payload(raw: dict[str, object]) -> dict[str, object]:
    """contexts_delta.json 구조 → 스크립트 내부 구조로 정규화.

    주요 매핑:
    - shading_objects → elements
    - geometry.surface_vertices_m → vertices
    - material.preset_key → material_name (소문자 preset 키)
    - material.optical.thermal_emittance → optical.thermal_absorptance (동의어 매핑)
    - material.optical.solar_transmittance → optical.transmittance (동의어 매핑)
    - target_building_id: 없으면 "TestBuilding" 기본값
    - units: coordinate_system.units_length 값 또는 "m"
    """
    if "elements" in raw:
        # 이미 내부 형식이면 그대로 반환
        return raw

    elements: list[dict[str, object]] = []
    for obj in raw.get("shading_objects", []):
        geo = obj.get("geometry", {})
        mat = obj.get("material", {})

        # optical 소스 우선순위:
        # 1) obj.optical_properties (contexts_delta.json schema 1.1 top-level)
        # 2) mat.optical (구 포맷)
        # 3) 빈 dict → preset 폴백
        if "optical_properties" in obj and isinstance(obj["optical_properties"], dict):
            raw_optical: dict[str, object] = dict(obj["optical_properties"])
        else:
            raw_optical = mat.get("optical", {})

        # thermal_emittance → thermal_absorptance, solar_transmittance → transmittance
        optical: dict[str, object] = {}
        for src_key, dst_key in (
            ("solar_reflectance", "solar_reflectance"),
            ("visible_reflectance", "visible_reflectance"),
            ("thermal_emittance", "thermal_absorptance"),
            ("thermal_absorptance", "thermal_absorptance"),
            ("solar_transmittance", "transmittance"),
            ("transmittance", "transmittance"),
        ):
            if src_key in raw_optical and raw_optical[src_key] is not None:
                optical[dst_key] = raw_optical[src_key]

        # downstream_osm_target에서 transmittance 보완 (optical보다 우선순위 낮음)
        osm_target = obj.get("downstream_osm_target", {})
        if "transmittance" not in optical and "transmittance_schedule_constant" in osm_target:
            optical["transmittance"] = float(osm_target["transmittance_schedule_constant"])

        # transmits_light: raw_optical → materials[].thermal.transmits_light 순으로 확인
        transmits_light = bool(raw_optical.get("transmits_light", False))
        if not transmits_light:
            for mat_item in obj.get("materials", []):
                if mat_item.get("thermal", {}).get("transmits_light"):
                    transmits_light = True
                    break

        # material_name: top-level preset_key 우선, 없으면 mat.preset_key, 없으면 mat.revit_material_name
        preset_key = str(obj.get("preset_key", mat.get("preset_key", ""))).strip().lower()
        if not preset_key:
            preset_key = str(mat.get("revit_material_name", "unknown")).strip().lower()

        # element_id: top-level element_id 우선, 없으면 revit_element_id
        element_id = obj.get("element_id", obj.get("revit_element_id", ""))

        element: dict[str, object] = {
            "stable_id": str(obj.get("stable_id", "")),
            "element_id": str(element_id),
            "display_name": str(obj.get("display_name", obj.get("name", obj.get("stable_id", "")))),
            "semantic_type": str(obj.get("semantic_type", "ContextShading")),
            "shading_surface_type": str(obj.get("shading_surface_type", "Site")),
            "material_name": preset_key,
            "transmits_light": transmits_light,
            "vertices": geo.get("surface_vertices_m", geo.get("vertices", [])),
            "optical": optical,
        }
        elements.append(element)

    coord_sys = raw.get("coordinate_system", {})
    # schema 2.0: coordinate_system.units / schema 1.x: coordinate_system.units_length
    units = str(coord_sys.get("units", coord_sys.get("units_length", "m")))

    return {
        "target_building_id": str(raw.get("target_building_id", "TestBuilding")),
        "coordinate_system": coord_sys,
        "units": units,
        "elements": elements,
    }


def main() -> None:
    args = parse_args()
    raw = load_json(args.input_json)
    payload = normalize_payload(raw)
    groups = build_groups(payload["elements"])
    graph = build_graph(payload, groups)
    ttl = serialize_graph(graph)
    openstudio_variables = build_openstudio_variables(payload, groups)

    write_text(args.output_ttl, ttl)
    if args.output_ontology_ttl:
        write_text(args.output_ontology_ttl, ttl)
    write_json(args.output_openstudio_json, openstudio_variables)

    print(f"입력 JSON: {args.input_json}")
    print(f"출력 TTL (results): {args.output_ttl}")
    print(f"출력 TTL (ontology): {args.output_ontology_ttl}")
    print(f"출력 OpenStudio 변수 JSON: {args.output_openstudio_json}")
    print(f"처리한 shading 수: {len(payload['elements'])}")
    print(f"광학 그룹 수(material × optical 시그니처 dedup): {len(groups)}")
    print(f"transmittance > 0 schedule 수: {len(openstudio_variables.get('schedules', []))}")
    transparent_groups = sum(1 for g in groups.values() if g.get("transmits_light"))
    print(f"isTransparent=true 그룹 수: {transparent_groups}")


if __name__ == "__main__":
    main()
