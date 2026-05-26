# 위에서 만든 openstudio_shading_variables.json을 calibrated OSM에 주입해
# TestBuilding_calibrated_with_ontology_shading.osm 생성.
# 추가 사항:
#   - transmittance > 0 인 그룹마다 OS:Schedule:Constant + OS:ScheduleTypeLimits 생성
#   - 해당 ShadingSurface의 Transmittance Schedule Name을 schedule handle에 연결
#   - openstudio SDK로 OS:SimulationControl.solarDistribution = FullExteriorWithReflections 갱신
from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
INPUT_OSM = PROJECT_DIR / "output" / "baseline_no_context.osm"
INPUT_OPENSTUDIO_JSON = PROJECT_DIR / "results" / "openstudio_shading_variables.json"
OUTPUT_OSM = PROJECT_DIR / "output" / "framework_context_enriched.osm"

UUID_NAMESPACE = uuid.UUID("9c0cf72c-b1e6-4df2-bddb-4be90b6fd65a")


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_json(path: Path) -> dict[str, object]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def save_text(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")


def make_handle(*parts: str) -> str:
    token = "::".join(parts)
    return "{" + str(uuid.uuid5(UUID_NAMESPACE, token)) + "}"


def has_existing_stable_id(osm_text: str, stable_id: str) -> bool:
    return stable_id in osm_text


def has_existing_object_name(osm_text: str, name: str) -> bool:
    return f"\n  {name}," in osm_text or f"\n  {name};" in osm_text


def render_schedule_type_limits(stl: dict[str, object]) -> str:
    handle = make_handle("schedule-type-limits", str(stl["name"]))
    return "\n".join(
        [
            "OS:ScheduleTypeLimits,",
            f"  {handle}, !- Handle",
            f"  {stl['name']}, !- Name",
            f"  {float(stl['lower_limit']):.6f}, !- Lower Limit Value",
            f"  {float(stl['upper_limit']):.6f}, !- Upper Limit Value",
            f"  {stl['numeric_type']}, !- Numeric Type",
            f"  {stl['unit_type']}; !- Unit Type",
            "",
        ]
    )


def render_schedule_constant(schedule: dict[str, object]) -> str:
    handle = make_handle("schedule-constant", str(schedule["name"]))
    type_limits_handle = make_handle("schedule-type-limits", str(schedule["schedule_type_limits"]))
    return "\n".join(
        [
            "OS:Schedule:Constant,",
            f"  {handle}, !- Handle",
            f"  {schedule['name']}, !- Name",
            f"  {type_limits_handle}, !- Schedule Type Limits Name",
            f"  {float(schedule['value']):.6f}; !- Value",
            "",
        ]
    )


def render_material(material: dict[str, object]) -> str:
    handle = make_handle("material", str(material["name"]))
    additional_handle = make_handle("material-additional", str(material["name"]))
    name = str(material["name"])

    return "\n".join(
        [
            "OS:Material,",
            f"  {handle},                                 !- Handle",
            f"  {name},                                  !- Name",
            f"  {material['roughness']},                            !- Roughness",
            f"  {float(material['thickness_m']):.6f},                                 !- Thickness {{m}}",
            f"  {float(material['conductivity_w_per_mk']):.6f},                                 !- Conductivity {{W/m-K}}",
            f"  {float(material['density_kg_per_m3']):.6f},                                 !- Density {{kg/m3}}",
            f"  {float(material['specific_heat_j_per_kgk']):.6f},                                 !- Specific Heat {{J/kg-K}}",
            f"  {float(material['thermal_absorptance']):.6f},                                 !- Thermal Absorptance",
            f"  {float(material['solar_absorptance']):.6f},                                 !- Solar Absorptance",
            f"  {float(material['visible_absorptance']):.6f};                                !- Visible Absorptance",
            "",
            "OS:AdditionalProperties,",
            f"  {additional_handle}, !- Handle",
            f"  {handle}, !- Object Name",
            "  gbXMLId,                                !- Feature Name 1",
            "  String,                                 !- Feature Data Type 1",
            f"  {name},                                !- Feature Value 1",
            "  displayName,                            !- Feature Name 2",
            "  String,                                 !- Feature Data Type 2",
            f"  {name};                                !- Feature Value 2",
            "",
        ]
    )


def render_construction(construction: dict[str, object]) -> str:
    handle = make_handle("construction", str(construction["name"]))
    additional_handle = make_handle("construction-additional", str(construction["name"]))
    layer_name = str(construction["material_layers"][0])
    layer_handle = make_handle("material", layer_name)
    name = str(construction["name"])

    return "\n".join(
        [
            "OS:Construction,",
            f"  {handle}, !- Handle",
            f"  {name}, !- Name",
            "  ,                                       !- Surface Rendering Name",
            f"  {layer_handle}; !- Layer 1",
            "",
            "OS:AdditionalProperties,",
            f"  {additional_handle}, !- Handle",
            f"  {handle}, !- Object Name",
            "  gbXMLId,                                !- Feature Name 1",
            "  String,                                 !- Feature Data Type 1",
            f"  {name}, !- Feature Value 1",
            "  displayName,                            !- Feature Name 2",
            "  String,                                 !- Feature Data Type 2",
            f"  {name}; !- Feature Value 2",
            "",
        ]
    )


def render_shading_group(group: dict[str, object]) -> str:
    handle = make_handle("shading-group", str(group["name"]))
    # OSM 스펙: Shaded Object Name은 Space-type에만 필수, Site/Building은 빈 값이 정상
    shading_type = str(group.get("shading_surface_type", "Building"))
    shaded_object = ""
    if shading_type.lower() == "space" and group.get("shaded_object_name"):
        shaded_object = str(group["shaded_object_name"])

    return "\n".join(
        [
            "OS:ShadingSurfaceGroup,",
            f"  {handle}, !- Handle",
            f"  {group['name']}, !- Name",
            f"  {shading_type},                               !- Shading Surface Type",
            "  ,                                       !- Space Name",
            f"  {float(group['direction_of_relative_north_deg']):.6f},                                     !- Direction of Relative North {{deg}}",
            f"  {float(group['x_origin_m']):.6f},                                     !- X Origin {{m}}",
            f"  {float(group['y_origin_m']):.6f},                                     !- Y Origin {{m}}",
            f"  {float(group['z_origin_m']):.6f},                                     !- Z Origin {{m}}",
            f"  {shaded_object};                                       !- Shaded Object Name",
            "",
        ]
    )


def render_shading_surface(surface: dict[str, object]) -> str:
    surface_handle = make_handle("shading-surface", str(surface["stable_id"]))
    group_handle = make_handle("shading-group", str(surface["group_name"]))
    additional_handle = make_handle("shading-surface-additional", str(surface["stable_id"]))
    vertices = surface["vertices"]
    transmittance_schedule_name = surface.get("transmittance_schedule_name")
    schedule_field = (
        make_handle("schedule-constant", str(transmittance_schedule_name))
        if transmittance_schedule_name
        else ""
    )

    lines = [
        "OS:ShadingSurface,",
        f"  {surface_handle}, !- Handle",
        f"  {surface['display_name']},                                !- Name",
        f"  {surface['construction_name']},                                !- Construction Name",
        f"  {group_handle}, !- Shading Surface Group Name",
        f"  {schedule_field},                                       !- Transmittance Schedule Name",
        "  ,                                       !- Number of Vertices",
    ]
    for index, vertex in enumerate(vertices, start=1):
        terminal = ";" if index == len(vertices) else ","
        lines.append(
            f"  {float(vertex[0]):.6f}, {float(vertex[1]):.6f}, {float(vertex[2]):.6f}{terminal}             !- X,Y,Z Vertex {index} {{m}}"
        )

    lines.extend(
        [
            "",
            "OS:AdditionalProperties,",
            f"  {additional_handle}, !- Handle",
            f"  {surface_handle}, !- Object Name",
            "  gbXMLId,                                !- Feature Name 1",
            "  String,                                 !- Feature Data Type 1",
            f"  {surface['stable_id']},                             !- Feature Value 1",
            "  displayName,                            !- Feature Name 2",
            "  String,                                 !- Feature Data Type 2",
            f"  {surface['display_name']},                                !- Feature Value 2",
            "  CADObjectId,                            !- Feature Name 3",
            "  String,                                 !- Feature Data Type 3",
            f"  {surface['element_id']};                                 !- Feature Value 3",
            "",
        ]
    )
    return "\n".join(lines)


def render_objects(payload: dict[str, object], base_osm_text: str) -> str:
    blocks: list[str] = []

    for stl in payload.get("schedule_type_limits", []):
        if not has_existing_object_name(base_osm_text, str(stl["name"])):
            blocks.append(render_schedule_type_limits(stl))

    for schedule in payload.get("schedules", []):
        if not has_existing_object_name(base_osm_text, str(schedule["name"])):
            blocks.append(render_schedule_constant(schedule))

    for material in payload["materials"]:
        if not has_existing_object_name(base_osm_text, str(material["name"])):
            blocks.append(render_material(material))

    for construction in payload["constructions"]:
        if not has_existing_object_name(base_osm_text, str(construction["name"])):
            blocks.append(render_construction(construction))

    for group in payload["shading_surface_groups"]:
        if not has_existing_object_name(base_osm_text, str(group["name"])):
            blocks.append(render_shading_group(group))

    for surface in payload["shading_surfaces"]:
        if not has_existing_stable_id(base_osm_text, str(surface["stable_id"])):
            blocks.append(render_shading_surface(surface))

    return "".join(blocks)


def inject_objects(base_osm_text: str, object_text: str) -> str:
    if not object_text.strip():
        return base_osm_text

    marker = "\nOS:WeatherFile,"
    insert_at = base_osm_text.find(marker)
    if insert_at == -1:
        if base_osm_text.endswith("\n"):
            return base_osm_text + "\n" + object_text
        return base_osm_text + "\n\n" + object_text

    return base_osm_text[:insert_at] + "\n" + object_text + base_osm_text[insert_at:]


def update_simulation_control_with_openstudio(osm_path: Path, solar_distribution: str) -> bool:
    """openstudio SDK로 OS:SimulationControl.solarDistribution 안전 갱신.
    openstudio 미설치 시 False 반환."""
    try:
        import openstudio  # type: ignore
    except ImportError:
        return False

    loaded = openstudio.osversion.VersionTranslator().loadModel(
        openstudio.path(str(osm_path))
    )
    if not loaded.is_initialized():
        raise RuntimeError(f"openstudio가 OSM을 불러오지 못했습니다: {osm_path}")
    model = loaded.get()
    sim_control = model.getSimulationControl()
    sim_control.setSolarDistribution(solar_distribution)
    saved = model.save(openstudio.path(str(osm_path)), True)
    if not saved:
        raise RuntimeError(f"openstudio가 OSM 저장에 실패했습니다: {osm_path}")
    return True


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="OpenStudio shading 변수 JSON을 calibrated OSM에 삽입해 새 OSM을 생성합니다."
    )
    parser.add_argument("--input-osm", type=Path, default=INPUT_OSM)
    parser.add_argument("--input-openstudio-json", type=Path, default=INPUT_OPENSTUDIO_JSON)
    parser.add_argument("--output-osm", type=Path, default=OUTPUT_OSM)
    parser.add_argument(
        "--skip-simulation-control",
        action="store_true",
        help="openstudio SDK를 통한 SimulationControl 갱신 건너뛰기",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    base_osm_text = load_text(args.input_osm)
    payload = load_json(args.input_openstudio_json)
    object_text = render_objects(payload, base_osm_text)
    output_text = inject_objects(base_osm_text, object_text)
    save_text(args.output_osm, output_text)

    sim_updated = False
    if not args.skip_simulation_control:
        sim_target = str(payload.get("simulation_control", {}).get("solar_distribution", "FullExteriorWithReflections"))
        sim_updated = update_simulation_control_with_openstudio(args.output_osm, sim_target)

    inserted_surfaces = sum(
        1
        for surface in payload["shading_surfaces"]
        if not has_existing_stable_id(base_osm_text, str(surface["stable_id"]))
    )
    inserted_schedules = sum(
        1
        for schedule in payload.get("schedules", [])
        if not has_existing_object_name(base_osm_text, str(schedule["name"]))
    )
    print(f"입력 OSM: {args.input_osm}")
    print(f"입력 OpenStudio 변수 JSON: {args.input_openstudio_json}")
    print(f"출력 OSM: {args.output_osm}")
    print(f"새로 반영한 shading surface 수: {inserted_surfaces}")
    print(f"새로 추가한 transmittance schedule 수: {inserted_schedules}")
    if sim_updated:
        print(
            f"OS:SimulationControl.solarDistribution 갱신: "
            f"{payload.get('simulation_control', {}).get('solar_distribution')}"
        )
    elif args.skip_simulation_control:
        print("SimulationControl 갱신 스킵 (--skip-simulation-control)")
    else:
        print("SimulationControl 갱신 미실행 (openstudio SDK 미설치) — 수동 확인 권장")


if __name__ == "__main__":
    main()
