# shading 적용 전/후 두 OSM을 비교해 새로 추가된 shading surface 정보를 contexts_delta.json으로 추출.
# 출력 스키마는 generate_shading_ontology_and_openstudio.py 입력 형식과 정합:
#   {target_building_id, coordinate_system, units, source_system, schema_version,
#    selection_scope, selection_count, elements: [{stable_id, element_id, display_name,
#    semantic_type, shading_surface_type, material_name, vertices, optical?}]}
# 광학 변수는 비워두고 generate 쪽 default 프리셋이 적용됨.
from __future__ import annotations

import argparse
import json
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
BASE_OSM = PROJECT_DIR / "output" / "baseline_no_context.osm"
SHADING_OSM = PROJECT_DIR / "output" / "framework_context_enriched.osm"
OUTPUT_JSON = PROJECT_DIR / "results" / "contexts_delta.json"

DEFAULT_TARGET_BUILDING_ID = "TestBuilding"
DEFAULT_COORDINATE_SYSTEM = "Project"
DEFAULT_UNITS = "m"
DEFAULT_SEMANTIC_TYPE = "ContextBuilding"
DEFAULT_MATERIAL_NAME = "Concrete"
SCHEMA_VERSION = "1.0"


def load_osm_text(osm_path: Path) -> str:
    return osm_path.read_text(encoding="utf-8")


def rounded_vertex(vertex: tuple[float, float, float], digits: int = 6) -> tuple[float, float, float]:
    return tuple(round(value, digits) for value in vertex)


def polygon_signature(
    vertices: list[tuple[float, float, float]],
) -> tuple[tuple[float, float, float], ...]:
    return tuple(rounded_vertex(vertex) for vertex in vertices)


def extract_value(raw_line: str) -> str:
    value = raw_line.split("!-", 1)[0].strip()
    if value.endswith(",") or value.endswith(";"):
        value = value[:-1].strip()
    return value


def split_objects(osm_text: str) -> list[list[str]]:
    blocks: list[list[str]] = []
    current_block: list[str] = []

    for raw_line in osm_text.splitlines():
        line = raw_line.rstrip()
        if not line:
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        if not current_block and not line.startswith("OS:"):
            continue
        current_block.append(line)
        if line.strip().endswith(";"):
            blocks.append(current_block)
            current_block = []

    if current_block:
        blocks.append(current_block)

    return blocks


def parse_shading_surface_groups(osm_text: str) -> dict[str, dict[str, object]]:
    groups: dict[str, dict[str, object]] = {}

    for block in split_objects(osm_text):
        if block[0].strip() != "OS:ShadingSurfaceGroup,":
            continue

        fields = [extract_value(line) for line in block[1:]]
        handle = fields[0]
        groups[handle] = {
            "handle": handle,
            "name": fields[1] or None,
            "shading_surface_type": fields[2] or "Building",
            "space_name": fields[3] or None,
        }

    return groups


def parse_vertex(value: str) -> tuple[float, float, float]:
    x_str, y_str, z_str = [item.strip() for item in value.split(",")]
    return (float(x_str), float(y_str), float(z_str))


def parse_shading_surfaces(osm_text: str) -> list[dict[str, object]]:
    surfaces: list[dict[str, object]] = []

    for block in split_objects(osm_text):
        if block[0].strip() != "OS:ShadingSurface,":
            continue

        fields = [extract_value(line) for line in block[1:]]
        vertices = [parse_vertex(vertex_value) for vertex_value in fields[5:] if vertex_value]
        surfaces.append(
            {
                "handle": fields[0],
                "name": fields[1],
                "construction_name": fields[2] or None,
                "group_handle": fields[3] or None,
                "vertices": vertices,
            }
        )

    return surfaces


def shading_surface_to_element(
    shading_surface: dict[str, object],
    groups_by_handle: dict[str, dict[str, object]],
    *,
    default_material_name: str,
    default_semantic_type: str,
) -> dict[str, object]:
    vertices = shading_surface["vertices"]
    group = groups_by_handle.get(shading_surface["group_handle"], {})
    handle = str(shading_surface["handle"])
    display_name = str(shading_surface["name"])

    return {
        "stable_id": handle,
        "element_id": handle,
        "display_name": display_name,
        "semantic_type": default_semantic_type,
        "shading_surface_type": str(group.get("shading_surface_type", "Building")),
        "material_name": default_material_name,
        "vertices": [
            [round(vertex[0], 6), round(vertex[1], 6), round(vertex[2], 6)]
            for vertex in vertices
        ],
    }


def surface_key(
    shading_surface: dict[str, object],
) -> tuple[str, tuple[tuple[float, float, float], ...]]:
    return shading_surface["name"], polygon_signature(shading_surface["vertices"])


def extract_added_elements(
    base_osm_text: str,
    shading_osm_text: str,
    *,
    default_material_name: str,
    default_semantic_type: str,
) -> list[dict[str, object]]:
    base_surfaces = parse_shading_surfaces(base_osm_text)
    shading_surfaces = parse_shading_surfaces(shading_osm_text)
    groups_by_handle = parse_shading_surface_groups(shading_osm_text)

    base_surface_keys = {surface_key(surface) for surface in base_surfaces}

    added: list[dict[str, object]] = []
    for shading_surface in shading_surfaces:
        if surface_key(shading_surface) in base_surface_keys:
            continue
        added.append(
            shading_surface_to_element(
                shading_surface,
                groups_by_handle,
                default_material_name=default_material_name,
                default_semantic_type=default_semantic_type,
            )
        )

    return added


def build_payload(
    elements: list[dict[str, object]],
    *,
    target_building_id: str,
    coordinate_system: str,
    units: str,
    source_system: str,
    selection_scope: str,
) -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "source_system": source_system,
        "target_building_id": target_building_id,
        "coordinate_system": coordinate_system,
        "units": units,
        "selection_scope": selection_scope,
        "selection_count": len(elements),
        "elements": elements,
    }


def save_json(payload: dict[str, object], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="두 OSM 파일을 비교해 추가된 shading surface 정보를 generate 호환 JSON으로 추출합니다."
    )
    parser.add_argument("--base-osm", type=Path, default=BASE_OSM)
    parser.add_argument("--shading-osm", type=Path, default=SHADING_OSM)
    parser.add_argument("--output-json", type=Path, default=OUTPUT_JSON)
    parser.add_argument("--target-building-id", default=DEFAULT_TARGET_BUILDING_ID)
    parser.add_argument("--coordinate-system", default=DEFAULT_COORDINATE_SYSTEM)
    parser.add_argument("--units", default=DEFAULT_UNITS)
    parser.add_argument("--default-material", default=DEFAULT_MATERIAL_NAME)
    parser.add_argument("--default-semantic", default=DEFAULT_SEMANTIC_TYPE)
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    base_osm_text = load_osm_text(args.base_osm)
    shading_osm_text = load_osm_text(args.shading_osm)
    elements = extract_added_elements(
        base_osm_text,
        shading_osm_text,
        default_material_name=args.default_material,
        default_semantic_type=args.default_semantic,
    )
    payload = build_payload(
        elements,
        target_building_id=args.target_building_id,
        coordinate_system=args.coordinate_system,
        units=args.units,
        source_system=f"OSM_diff:{args.base_osm.name}->{args.shading_osm.name}",
        selection_scope="OSM_diff",
    )
    save_json(payload, args.output_json)

    print(f"기준 OSM: {args.base_osm}")
    print(f"비교 OSM: {args.shading_osm}")
    print(f"추가된 shading element 수: {len(elements)}")
    print(f"기본 material_name: {args.default_material}")
    print(f"기본 semantic_type: {args.default_semantic}")
    print(f"출력 JSON: {args.output_json}")
    print("(광학 4종 변수는 generate 단계의 material 프리셋 기본값으로 채워집니다)")


if __name__ == "__main__":
    main()
