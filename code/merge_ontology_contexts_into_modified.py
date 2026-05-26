from __future__ import annotations

import argparse
import shutil
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
SOURCE_OSM = PROJECT_DIR / "output" / "framework_context_enriched.osm"
TARGET_OSM = PROJECT_DIR / "output" / "bem_modified.osm"

EXCLUDED_IMPORT_TYPES = {
    "OS:Version",
    "OS:Site",
    "OS:Building",
    "OS:WeatherFile",
    "OS:Space",
    "OS:Surface",
    "OS:SubSurface",
    "OS:ShadingSurface",
    "OS:ShadingSurfaceGroup",
}

REMOVED_TARGET_TYPES = {
    "OS:ThermalZone",
    "OS:Node",
    "OS:Connection",
    "OS:PortList",
    "OS:Sizing:Zone",
    "OS:ZoneHVAC:EquipmentList",
}


@dataclass
class OSMBlock:
    object_type: str
    handle: str
    lines: list[str]

    @property
    def text(self) -> str:
        return "".join(self.lines)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def parse_blocks(text: str) -> list[OSMBlock]:
    raw_blocks: list[list[str]] = []
    current: list[str] = []

    for line in text.splitlines(keepends=True):
        if line.startswith("OS:") and current:
            raw_blocks.append(current)
            current = [line]
        else:
            current.append(line)

    if current:
        raw_blocks.append(current)

    blocks: list[OSMBlock] = []
    for lines in raw_blocks:
        if not lines or not lines[0].startswith("OS:"):
            continue
        object_type = lines[0].strip().rstrip(",")
        handle = ""
        if len(lines) > 1:
            handle = clean_field(lines[1])
        blocks.append(OSMBlock(object_type=object_type, handle=handle, lines=lines))
    return blocks


def clean_field(line: str) -> str:
    return line.split("!")[0].strip().rstrip(",;")


def field_line_index(block: OSMBlock, label: str) -> int | None:
    for index, line in enumerate(block.lines):
        if f"!- {label}" in line or f"! {label}" in line:
            return index
    return None


def field_value(block: OSMBlock, label: str) -> str:
    index = field_line_index(block, label)
    if index is None:
        return ""
    return clean_field(block.lines[index])


def replace_field_line(block: OSMBlock, label: str, replacement: str) -> None:
    index = field_line_index(block, label)
    if index is None:
        return

    line = block.lines[index]
    parts = line.split("!", 1)
    suffix = "!" + parts[1] if len(parts) > 1 else ""
    indent = line[: len(line) - len(line.lstrip(" "))]
    block.lines[index] = f"{indent}{replacement}{suffix}"


def build_space_map(blocks: list[OSMBlock]) -> dict[str, OSMBlock]:
    space_map: dict[str, OSMBlock] = {}
    for block in blocks:
        if block.object_type != "OS:Space":
            continue
        name = field_value(block, "Name")
        if name:
            space_map[name] = block
    return space_map


def build_handle_set(blocks: list[OSMBlock]) -> set[str]:
    return {block.handle for block in blocks if block.handle}


def additional_properties_target(block: OSMBlock) -> str:
    if block.object_type != "OS:AdditionalProperties":
        return ""
    return field_value(block, "Object Name")


def should_remove_target_block(block: OSMBlock, removed_zone_handles: set[str]) -> bool:
    if block.object_type in REMOVED_TARGET_TYPES:
        return True
    if block.object_type == "OS:AdditionalProperties":
        return additional_properties_target(block) in removed_zone_handles
    return False


def select_import_blocks(source_blocks: list[OSMBlock], target_handles: set[str]) -> list[OSMBlock]:
    selected: list[OSMBlock] = []
    for block in source_blocks:
        if block.object_type in EXCLUDED_IMPORT_TYPES:
            continue
        if not block.handle:
            continue
        if block.handle in target_handles:
            continue
        selected.append(block)
    return selected


def update_target_spaces(
    target_blocks: list[OSMBlock],
    source_space_map: dict[str, OSMBlock],
) -> tuple[int, list[str]]:
    updated = 0
    missing: list[str] = []

    for block in target_blocks:
        if block.object_type != "OS:Space":
            continue
        name = field_value(block, "Name")
        source_block = source_space_map.get(name)
        if source_block is None:
            missing.append(name)
            continue

        for label in (
            "Default Construction Set Name",
            "Default Schedule Set Name",
            "Building Story Name",
            "Thermal Zone Name",
        ):
            source_value = field_value(source_block, label)
            if source_value:
                replace_field_line(block, label, f"{source_value}, ")
        updated += 1

    return updated, missing


def merge_models(source_text: str, target_text: str) -> tuple[str, dict[str, object]]:
    source_blocks = parse_blocks(source_text)
    target_blocks = parse_blocks(target_text)

    source_space_map = build_space_map(source_blocks)
    target_handles = build_handle_set(target_blocks)
    removed_zone_handles = {
        block.handle for block in target_blocks if block.object_type == "OS:ThermalZone" and block.handle
    }

    updated_spaces, missing_spaces = update_target_spaces(target_blocks, source_space_map)
    cleaned_target_blocks = [
        block for block in target_blocks if not should_remove_target_block(block, removed_zone_handles)
    ]
    import_blocks = select_import_blocks(source_blocks, target_handles)

    merged_text = "".join(block.text for block in cleaned_target_blocks)

    insert_before = "\nOS:WeatherFile,"
    insertion = "".join(block.text for block in import_blocks)
    if insertion:
        position = merged_text.find(insert_before)
        if position >= 0:
            merged_text = merged_text[:position] + "\n" + insertion + merged_text[position:]
        else:
            if not merged_text.endswith("\n"):
                merged_text += "\n"
            merged_text += insertion

    stats = {
        "updated_spaces": updated_spaces,
        "missing_spaces": missing_spaces,
        "imported_blocks": len(import_blocks),
        "removed_target_zone_handles": len(removed_zone_handles),
    }
    return merged_text, stats


def main() -> None:
    parser = argparse.ArgumentParser(
        description="framework_context_enriched.osm의 floor/zone/system 정보를 bem_modified.osm에 이식합니다."
    )
    parser.add_argument("--source", type=Path, default=SOURCE_OSM)
    parser.add_argument("--target", type=Path, default=TARGET_OSM)
    parser.add_argument("--output", type=Path, default=TARGET_OSM)
    parser.add_argument("--backup", action="store_true")
    args = parser.parse_args()

    source_text = read_text(args.source)
    target_text = read_text(args.target)
    merged_text, stats = merge_models(source_text, target_text)

    if args.backup and args.output == args.target:
        backup_path = args.target.with_suffix(args.target.suffix + ".bak")
        shutil.copyfile(args.target, backup_path)
        print(f"백업 생성: {backup_path}")

    write_text(args.output, merged_text)

    print(f"source: {args.source}")
    print(f"target: {args.target}")
    print(f"output: {args.output}")
    print(f"updated spaces: {stats['updated_spaces']}")
    print(f"imported blocks: {stats['imported_blocks']}")
    print(f"removed target thermal zones: {stats['removed_target_zone_handles']}")
    if stats["missing_spaces"]:
        print("missing spaces:", ", ".join(stats["missing_spaces"]))


if __name__ == "__main__":
    main()
