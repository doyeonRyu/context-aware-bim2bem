# Brick 확장 TTL 파일을 파싱해 HTML/DOT 형태의 그래프로 시각화
from __future__ import annotations

import argparse
import html
from collections import defaultdict, deque
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_INPUT_TTL = BASE_DIR / "testbuilding_brick_extension.ttl"
DEFAULT_OUTPUT_HTML = BASE_DIR / "testbuilding_brick_extension_graph.html"
DEFAULT_OUTPUT_DOT = BASE_DIR / "testbuilding_brick_extension_graph.dot"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="간단한 Turtle(.ttl) 파일을 HTML 그래프로 시각화합니다."
    )
    parser.add_argument("--input-ttl", type=Path, default=DEFAULT_INPUT_TTL)
    parser.add_argument("--output-html", type=Path, default=DEFAULT_OUTPUT_HTML)
    parser.add_argument("--output-dot", type=Path, default=DEFAULT_OUTPUT_DOT)
    return parser.parse_args()


def strip_comments(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        if "#" in line:
            in_string = False
            escaped = False
            kept: list[str] = []
            for ch in line:
                if ch == "\\" and in_string:
                    escaped = not escaped
                    kept.append(ch)
                    continue
                if ch == '"' and not escaped:
                    in_string = not in_string
                if ch == "#" and not in_string:
                    break
                kept.append(ch)
                escaped = False
            lines.append("".join(kept))
        else:
            lines.append(line)
    return "\n".join(lines)


def tokenize_ttl(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    length = len(text)

    while i < length:
        ch = text[i]

        if ch.isspace():
            i += 1
            continue

        if ch in ";,.":
            tokens.append(ch)
            i += 1
            continue

        if ch == '"':
            start = i
            i += 1
            escaped = False
            while i < length:
                current = text[i]
                if current == "\\" and not escaped:
                    escaped = True
                    i += 1
                    continue
                if current == '"' and not escaped:
                    i += 1
                    break
                escaped = False
                i += 1

            while i < length and not text[i].isspace() and text[i] not in ";,.":
                i += 1
            tokens.append(text[start:i])
            continue

        if ch == "<":
            start = i
            i += 1
            while i < length and text[i] != ">":
                i += 1
            i += 1
            tokens.append(text[start:i])
            continue

        start = i
        while i < length and not text[i].isspace() and text[i] not in ";,.":
            i += 1
        tokens.append(text[start:i])

    return tokens


def parse_ttl(text: str) -> tuple[dict[str, str], list[tuple[str, str, str]]]:
    prefixes: dict[str, str] = {}
    triples: list[tuple[str, str, str]] = []
    tokens = tokenize_ttl(strip_comments(text))
    i = 0

    while i < len(tokens):
        if tokens[i] == "@prefix":
            prefix_name = tokens[i + 1]
            iri = tokens[i + 2]
            prefixes[prefix_name[:-1]] = iri[1:-1]
            i += 4
            continue

        subject = tokens[i]
        i += 1

        while i < len(tokens):
            predicate = tokens[i]
            i += 1

            while i < len(tokens):
                obj = tokens[i]
                i += 1
                triples.append((subject, predicate, obj))

                if i >= len(tokens):
                    break

                if tokens[i] == ",":
                    i += 1
                    continue

                if tokens[i] == ";":
                    i += 1
                    break

                if tokens[i] == ".":
                    i += 1
                    subject = ""
                    break

            if not subject:
                break

    return prefixes, triples


def is_literal(token: str) -> bool:
    return token.startswith('"')


def curie_local_name(token: str) -> str:
    if token == "a":
        return "type"
    if token.startswith("<") and token.endswith(">"):
        return token[1:-1].rsplit("/", 1)[-1].rsplit("#", 1)[-1]
    if ":" in token:
        return token.split(":", 1)[1]
    return token


def literal_value(token: str) -> str:
    if not token.startswith('"'):
        return token
    end = token.rfind('"')
    if end <= 0:
        return token
    return token[1:end]


def shorten(token: str, max_len: int = 36) -> str:
    text = curie_local_name(token)
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def build_graph_data(
    triples: list[tuple[str, str, str]],
) -> tuple[dict[str, dict[str, object]], list[dict[str, str]]]:
    nodes: dict[str, dict[str, object]] = {}
    edges: list[dict[str, str]] = []

    def ensure_node(node_id: str) -> dict[str, object]:
        if node_id not in nodes:
            nodes[node_id] = {
                "id": node_id,
                "label": shorten(node_id),
                "type": "",
                "attrs": [],
            }
        return nodes[node_id]

    for subject, predicate, obj in triples:
        subject_node = ensure_node(subject)
        pred_name = curie_local_name(predicate)

        if predicate == "a":
            if not is_literal(obj):
                object_node = ensure_node(obj)
                edges.append(
                    {
                        "source": subject,
                        "target": obj,
                        "label": "type",
                        "kind": "type",
                    }
                )
                if not subject_node["type"]:
                    subject_node["type"] = curie_local_name(obj)
            continue

        if pred_name == "label" and is_literal(obj):
            subject_node["label"] = literal_value(obj)
            continue

        if is_literal(obj):
            value = literal_value(obj)
            if len(value) > 64:
                value = value[:61] + "..."
            subject_node["attrs"].append(f"{pred_name}: {value}")
            continue

        ensure_node(obj)
        edges.append(
            {
                "source": subject,
                "target": obj,
                "label": pred_name,
                "kind": "relation",
            }
        )

    for node in nodes.values():
        if not node["type"]:
            node["type"] = "Resource"

    return nodes, edges


def assign_depths(nodes: dict[str, dict[str, object]], edges: list[dict[str, str]]) -> dict[str, int]:
    incoming: dict[str, int] = {node_id: 0 for node_id in nodes}
    adjacency: dict[str, list[str]] = defaultdict(list)

    for edge in edges:
        if edge["kind"] != "relation":
            continue
        adjacency[edge["source"]].append(edge["target"])
        incoming[edge["target"]] += 1

    roots = sorted([node_id for node_id, count in incoming.items() if count == 0])
    if not roots:
        roots = sorted(nodes)

    depth: dict[str, int] = {}
    queue: deque[tuple[str, int]] = deque((root, 0) for root in roots)

    while queue:
        node_id, level = queue.popleft()
        if node_id in depth and depth[node_id] <= level:
            continue
        depth[node_id] = level
        for neighbor in adjacency[node_id]:
            queue.append((neighbor, level + 1))

    for node_id in sorted(nodes):
        depth.setdefault(node_id, 0)

    return depth


def build_svg(nodes: dict[str, dict[str, object]], edges: list[dict[str, str]]) -> str:
    depth = assign_depths(nodes, edges)
    layers: dict[int, list[str]] = defaultdict(list)
    for node_id, layer in depth.items():
        layers[layer].append(node_id)

    for layer_nodes in layers.values():
        layer_nodes.sort(key=lambda item: str(nodes[item]["label"]))

    positions: dict[str, tuple[int, int]] = {}
    x_gap = 320
    y_gap = 170
    node_width = 240
    node_height = 96
    margin = 60

    max_x = 0
    max_y = 0

    for layer, layer_nodes in sorted(layers.items()):
        for row, node_id in enumerate(layer_nodes):
            x = margin + layer * x_gap
            y = margin + row * y_gap
            positions[node_id] = (x, y)
            max_x = max(max_x, x + node_width)
            max_y = max(max_y, y + node_height)

    palette = {
        "Ontology": "#ffe08a",
        "Building": "#8bd3dd",
        "RevitElement": "#f7a072",
        "ShadingSurface": "#b8e986",
        "VertexSet": "#d4b5ff",
        "ConstructionAssembly": "#ffcccb",
        "OpticalProperty": "#ffd166",
        "Class": "#c7d2fe",
        "ObjectProperty": "#bde0fe",
        "DatatypeProperty": "#d8f3dc",
        "Resource": "#e9ecef",
    }

    parts: list[str] = [
        f'<svg viewBox="0 0 {max_x + margin} {max_y + margin}" xmlns="http://www.w3.org/2000/svg">'
    ]
    parts.append(
        """
<defs>
  <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
    <path d="M 0 0 L 10 5 L 0 10 z" fill="#5c6770" />
  </marker>
</defs>
"""
    )

    for edge in edges:
        source_x, source_y = positions[edge["source"]]
        target_x, target_y = positions[edge["target"]]
        x1 = source_x + node_width
        y1 = source_y + node_height / 2
        x2 = target_x
        y2 = target_y + node_height / 2
        cx1 = x1 + 60
        cx2 = x2 - 60
        stroke_dash = ' stroke-dasharray="6 4"' if edge["kind"] == "type" else ""
        parts.append(
            f'<path d="M{x1},{y1} C{cx1},{y1} {cx2},{y2} {x2},{y2}" '
            f'stroke="#5c6770" stroke-width="2" fill="none" marker-end="url(#arrow)"{stroke_dash}/>'
        )
        label_x = (x1 + x2) / 2
        label_y = (y1 + y2) / 2 - 8
        parts.append(
            f'<text x="{label_x}" y="{label_y}" text-anchor="middle" '
            f'font-size="12" fill="#344054">{html.escape(edge["label"])}</text>'
        )

    for node_id, node in nodes.items():
        x, y = positions[node_id]
        fill = palette.get(str(node["type"]), "#e9ecef")
        attrs: list[str] = []
        parts.append(
            f'<rect x="{x}" y="{y}" width="{node_width}" height="{node_height}" rx="16" ry="16" '
            f'fill="{fill}" stroke="#243b53" stroke-width="1.5"/>'
        )
        parts.append(
            f'<text x="{x + 12}" y="{y + 22}" font-size="16" font-weight="700" fill="#102a43">'
            f"{html.escape(str(node['label']))}</text>"
        )
        parts.append(
            f'<text x="{x + 12}" y="{y + 42}" font-size="12" fill="#334e68">'
            f"{html.escape(str(node['type']))}</text>"
        )
    parts.append("</svg>")
    return "\n".join(parts)


def build_html(svg: str, input_name: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(input_name)} graph</title>
  <style>
    :root {{
      --bg: #f6f7eb;
      --panel: #fffdf8;
      --text: #102a43;
      --muted: #486581;
      --border: #d9e2ec;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Segoe UI", "Noto Sans KR", sans-serif;
      color: var(--text);
      background:
        radial-gradient(circle at top left, #fff3bf 0, transparent 28%),
        radial-gradient(circle at bottom right, #d0ebff 0, transparent 22%),
        var(--bg);
    }}
    .wrap {{
      padding: 24px;
    }}
    .panel {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 20px;
      box-shadow: 0 12px 30px rgba(16, 42, 67, 0.08);
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: 24px;
    }}
    p {{
      margin: 0 0 16px;
      color: var(--muted);
    }}
    .canvas {{
      overflow: auto;
      border: 1px solid var(--border);
      border-radius: 14px;
      background: #ffffff;
      padding: 12px;
    }}
    svg {{
      min-width: 100%;
      height: auto;
    }}
    .hint {{
      margin-top: 12px;
      font-size: 13px;
      color: var(--muted);
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="panel">
      <h1>Turtle Graph View</h1>
      <p>{html.escape(input_name)}의 리소스 관계를 노드-엣지 그래프로 정리한 결과입니다.</p>
      <div class="canvas">
        {svg}
      </div>
      <div class="hint">실선은 객체 속성, 점선은 <code>rdf:type</code> 관계입니다. 노드에는 이름과 타입만 표시합니다.</div>
    </div>
  </div>
</body>
</html>
"""


def build_dot(nodes: dict[str, dict[str, object]], edges: list[dict[str, str]]) -> str:
    lines = [
        "digraph ttl_graph {",
        '  rankdir=LR;',
        '  graph [bgcolor="white"];',
        '  node [shape=box, style="rounded,filled", color="#243b53", fillcolor="#e9ecef", fontname="Helvetica"];',
        '  edge [color="#5c6770", fontname="Helvetica"];',
    ]

    for node_id, node in sorted(nodes.items()):
        label_lines = [str(node["label"]), f"({node['type']})"]
        for attr in list(node["attrs"])[:2]:
            label_lines.append(attr)
        label = "\\n".join(label_lines).replace('"', '\\"')
        lines.append(f'  "{node_id}" [label="{label}"];')

    for edge in edges:
        style = ' [style="dashed"]' if edge["kind"] == "type" else ""
        edge_label = edge["label"].replace('"', '\\"')
        lines.append(
            f'  "{edge["source"]}" -> "{edge["target"]}" [label="{edge_label}"{", style=dashed" if edge["kind"] == "type" else ""}];'
        )

    lines.append("}")
    return "\n".join(lines) + "\n"


def main() -> None:
    args = parse_args()
    text = args.input_ttl.read_text(encoding="utf-8")
    _, triples = parse_ttl(text)
    nodes, edges = build_graph_data(triples)

    svg = build_svg(nodes, edges)
    args.output_html.write_text(build_html(svg, args.input_ttl.name), encoding="utf-8")
    args.output_dot.write_text(build_dot(nodes, edges), encoding="utf-8")

    print(f"입력 TTL: {args.input_ttl}")
    print(f"노드 수: {len(nodes)}")
    print(f"엣지 수: {len(edges)}")
    print(f"출력 HTML: {args.output_html}")
    print(f"출력 DOT: {args.output_dot}")


if __name__ == "__main__":
    main()
