from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from dataclasses import dataclass
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

try:
    from rdflib import Graph
except ImportError:  # pragma: no cover - optional dependency in runtime env
    Graph = None


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
TTL_PATH = PROJECT_DIR / "results" / "testbuilding_brick_extension.ttl"
DB_PATH = PROJECT_DIR / "warehouse" / "building_context.db"
ENV_PATH = PROJECT_DIR / ".env"
DEFAULT_LLM_API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_LLM_MODEL = "claude-sonnet-4-20250514"
DEFAULT_ANTHROPIC_VERSION = "2023-06-01"
BASELINE_LABEL = "baseline_no_context"
SCENARIO_ALIASES = {
    "baseline_no_context": ["baseline", "baseline_no_context"],
    "manual_context_geometry": ["manual_context_geometry", "manual_bim_bem"],
    "framework_context": [
        "framework_context",
        "framework_context_enriched",
        "framework_reflectance_transmittance",
        "framework_reflectance",
        "bem_ontology_contexts",
    ],
}
TTL_PROLOGUE = """
PREFIX bem: <urn:ontology:bem#>
PREFIX bot: <https://w3id.org/bot#>
PREFIX ibe: <urn:ontology:ibe#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX sb: <urn:ontology:testbuilding#>
"""


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Serve the frontend and a lightweight local API for TTL/SQLite-backed chat."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    return parser.parse_args()


@dataclass
class ChatResponse:
    body: str
    evidence: list[str]
    grounded: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "body": self.body,
            "evidence": self.evidence,
            "grounded": self.grounded,
        }


@dataclass
class KnowledgePacket:
    question: str
    facts: list[str]
    evidence: list[str]

    @property
    def has_facts(self) -> bool:
        return bool(self.facts)


def merge_packets(question: str, *packets: KnowledgePacket | None) -> KnowledgePacket | None:
    facts: list[str] = []
    evidence: list[str] = []
    for packet in packets:
        if packet is None:
            continue
        for fact in packet.facts:
            if fact not in facts:
                facts.append(fact)
        for item in packet.evidence:
            if item not in evidence:
                evidence.append(item)
    if not facts:
        return None
    return KnowledgePacket(question=question, facts=facts, evidence=evidence)


class LLMClient:
    def __init__(self) -> None:
        self.api_key = (
            os.getenv("ANTHROPIC_API_KEY")
            or os.getenv("LLM_API_KEY")
            or os.getenv("OPENAI_API_KEY", "")
        )
        self.api_url = os.getenv("LLM_API_URL", DEFAULT_LLM_API_URL)
        self.model = os.getenv("LLM_MODEL", DEFAULT_LLM_MODEL)
        self.anthropic_version = os.getenv(
            "ANTHROPIC_VERSION", DEFAULT_ANTHROPIC_VERSION
        )

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def answer_from_grounding(self, packet: KnowledgePacket) -> str:
        system_prompt = (
            "You are a grounded building-context assistant. "
            "Answer only from the provided grounding facts. "
            "If the facts are insufficient, say exactly: "
            "\"주어진 TTL/DB 근거만으로는 답변할 수 없습니다.\" "
            "Do not add outside knowledge, assumptions, or speculation. "
            "When the question asks to compare simulation results across scenarios, "
            "format the answer in Korean using: "
            "1) a short annual summary table, "
            "2) a comparison table with deltas and percentages, "
            "3) a brief interpretation paragraph. "
            "Only include values explicitly supported by the grounding facts."
        )
        facts_block = "\n".join(f"- {fact}" for fact in packet.facts)
        user_prompt = (
            f"질문:\n{packet.question}\n\n"
            f"근거 facts:\n{facts_block}\n\n"
            "위 facts만 사용해서 한국어로 짧고 정확하게 답변하세요."
        )
        payload = {
            "model": self.model,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
            "temperature": 0,
            "max_tokens": 512,
        }
        request = Request(
            self.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": self.anthropic_version,
            },
            method="POST",
        )
        with urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
        data = json.loads(raw)
        try:
            content = data["content"]
            text_parts = [
                block["text"]
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            return "\n".join(text_parts).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected LLM response shape: {data}") from exc


class DataService:
    def __init__(self, ttl_path: Path, db_path: Path) -> None:
        self.ttl_path = ttl_path
        self.db_path = db_path
        self._ttl_graph: Graph | None | bool = False

    def ttl_text(self) -> str:
        if not self.ttl_path.exists():
            return ""
        return self.ttl_path.read_text(encoding="utf-8")

    @property
    def ttl_query_enabled(self) -> bool:
        return Graph is not None and self.ttl_path.exists()

    def ttl_graph(self) -> Graph | None:
        if not self.ttl_query_enabled:
            return None
        if self._ttl_graph is False:
            graph = Graph()
            graph.parse(self.ttl_path, format="turtle")
            self._ttl_graph = graph
        return self._ttl_graph if isinstance(self._ttl_graph, Graph) else None

    def query_ttl(self, sparql: str) -> list[Any]:
        graph = self.ttl_graph()
        if graph is None:
            return []
        return list(graph.query(TTL_PROLOGUE + sparql))

    def query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        if not self.db_path.exists():
            return []
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def get_known_scenarios(self) -> list[str]:
        rows = self.query_all(
            """
            SELECT DISTINCT scenario_label
            FROM scenarios
            ORDER BY scenario_label
            """
        )
        labels = [str(row["scenario_label"]) for row in rows]
        for canonical in SCENARIO_ALIASES:
            if canonical not in labels:
                labels.append(canonical)
        return labels

    def resolve_scenario_label(self, label: str) -> str:
        canonical_key = label.casefold()
        for canonical, aliases in SCENARIO_ALIASES.items():
            if canonical_key == canonical.casefold():
                for candidate in [*aliases, canonical]:
                    metric_rows = self.query_all(
                        "SELECT 1 FROM result_metrics WHERE run_id = ? LIMIT 1",
                        (candidate,),
                    )
                    if metric_rows:
                        return candidate
                for candidate in [*aliases, canonical]:
                    rows = self.query_all(
                        "SELECT 1 FROM scenarios WHERE scenario_label = ? LIMIT 1",
                        (candidate,),
                    )
                    if rows:
                        return candidate
                return canonical
            for alias in aliases:
                if canonical_key == alias.casefold():
                    return self.resolve_scenario_label(canonical)
        return label

    def detect_scenarios_in_prompt(self, prompt: str) -> list[str]:
        normalized = prompt.casefold()
        matches: list[str] = []
        for canonical, aliases in SCENARIO_ALIASES.items():
            tokens = [canonical, *aliases]
            if any(token.casefold() in normalized for token in tokens):
                resolved = self.resolve_scenario_label(canonical)
                if resolved not in matches:
                    matches.append(resolved)
        for label in self.get_known_scenarios():
            if label.casefold() in normalized and label not in matches:
                matches.append(label)
        return matches

    def get_connected_sources(self) -> KnowledgePacket:
        ttl_exists = self.ttl_path.exists()
        db_exists = self.db_path.exists()
        facts = [
            f"TTL source path is `{self.ttl_path.relative_to(PROJECT_DIR)}`.",
            f"SQLite source path is `{self.db_path.relative_to(PROJECT_DIR)}`.",
            f"TTL file status is {'ready' if ttl_exists else 'missing'}.",
            f"DB file status is {'ready' if db_exists else 'missing'}.",
        ]
        return KnowledgePacket(
            question="connected sources",
            facts=facts,
            evidence=[
                f"TTL: {self.ttl_path.relative_to(PROJECT_DIR)}",
                f"DB: {self.db_path.relative_to(PROJECT_DIR)}",
            ],
        )

    def get_weather_summary(self, question: str) -> KnowledgePacket | None:
        rows = self.query_all(
            """
            SELECT w.city, w.country, w.timezone, w.epw_path, s.label AS site_label
            FROM weather_locations w
            LEFT JOIN sites s ON s.site_id = w.site_id
            ORDER BY w.city
            LIMIT 1
            """
        )
        if not rows:
            return None
        row = rows[0]
        facts = [
            f"Weather city is {row['city']}.",
            f"Weather country is {row['country']}.",
            f"Connected site label is {row['site_label']}.",
            f"Timezone is {row['timezone']}.",
            f"EPW path is `{row['epw_path']}`.",
        ]
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[
                "DB: weather_locations",
                "DB: sites",
                f"EPW: {row['epw_path']}",
            ],
        )

    def get_baseline_summary(self, question: str) -> KnowledgePacket | None:
        rows = self.query_all(
            """
            SELECT s.scenario_label, m.model_path, w.city, w.epw_path
            FROM scenarios s
            LEFT JOIN energy_models m ON m.model_id = s.model_id
            LEFT JOIN weather_locations w ON w.weather_id = s.weather_id
            WHERE s.scenario_label = ?
            LIMIT 1
            """,
            (self.resolve_scenario_label(BASELINE_LABEL),),
        )
        if not rows:
            return None
        row = rows[0]
        facts = [
            f"Scenario label is {row['scenario_label']}.",
            f"Connected model path is `{row['model_path']}`.",
            f"Connected weather city is {row['city']}.",
            f"Connected EPW path is `{row['epw_path']}`.",
        ]
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[
                "DB: scenarios",
                "DB: energy_models",
                "DB: weather_locations",
            ],
        )

    def get_scenario_list(self, question: str) -> KnowledgePacket | None:
        rows = self.query_all(
            """
            SELECT scenario_label, status
            FROM scenarios
            ORDER BY created_at, scenario_label
            """
        )
        if not rows:
            return None
        facts = [
            f"Scenario `{row['scenario_label']}` has status `{row['status']}`."
            for row in rows
        ]
        return KnowledgePacket(question=question, facts=facts, evidence=["DB: scenarios"])

    def get_peak_load_summary(self, question: str) -> KnowledgePacket | None:
        rows = self.query_all(
            """
            SELECT run_id, zone_name, value, unit
            FROM zone_loads
            WHERE load_type = 'cooling' AND period = 'DesignDay'
            ORDER BY value DESC
            LIMIT 3
            """
        )
        if not rows:
            return None
        facts = [
            f"Cooling DesignDay load for run `{row['run_id']}` zone `{row['zone_name']}` is {row['value']:.2f} {row['unit']}."
            for row in rows
        ]
        return KnowledgePacket(question=question, facts=facts, evidence=["DB: zone_loads"])

    def get_energy_summary_for_scenario(
        self,
        question: str,
        scenario_label: str,
    ) -> KnowledgePacket | None:
        rows = self.query_all(
            """
            SELECT run_id, metric_name, metric_value, metric_unit
            FROM result_metrics
            WHERE run_id = ?
              AND metric_name IN ('annual_electricity', 'annual_gas')
            ORDER BY metric_name
            """,
            (scenario_label,),
        )
        if not rows:
            return None
        facts = [
            f"Scenario `{row['run_id']}` has `{row['metric_name']}` = {row['metric_value']:.2f} {row['metric_unit']}."
            for row in rows
        ]
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=["DB: result_metrics"],
        )

    def get_all_energy_comparison(self, question: str) -> KnowledgePacket | None:
        target_order = [
            self.resolve_scenario_label("baseline_no_context"),
            self.resolve_scenario_label("manual_context_geometry"),
            self.resolve_scenario_label("framework_context"),
        ]
        rows = self.query_all(
            """
            SELECT run_id, metric_name, metric_value, metric_unit
            FROM result_metrics
            WHERE run_id IN (?, ?, ?)
              AND metric_name IN ('annual_electricity', 'annual_gas')
            ORDER BY run_id, metric_name
            """,
            tuple(target_order),
        )
        if not rows:
            return None

        metrics_by_run: dict[str, dict[str, tuple[float, str]]] = {}
        for row in rows:
            metrics_by_run.setdefault(str(row["run_id"]), {})[str(row["metric_name"])] = (
                float(row["metric_value"]),
                str(row["metric_unit"]),
            )

        facts: list[str] = []
        for run_id in target_order:
            if run_id not in metrics_by_run:
                continue
            elec = metrics_by_run[run_id].get("annual_electricity")
            gas = metrics_by_run[run_id].get("annual_gas")
            if elec:
                facts.append(
                    f"Scenario `{run_id}` annual electricity is {elec[0]:.1f} {elec[1]}."
                )
            if gas:
                facts.append(
                    f"Scenario `{run_id}` annual gas is {gas[0]:.1f} {gas[1]}."
                )

        comparison_pairs = [
            ("manual_context_geometry", "baseline_no_context"),
            ("framework_context", "baseline_no_context"),
            ("framework_context", "manual_context_geometry"),
        ]
        for raw_a, raw_b in comparison_pairs:
            scenario_a = self.resolve_scenario_label(raw_a)
            scenario_b = self.resolve_scenario_label(raw_b)
            values_a = metrics_by_run.get(scenario_a, {})
            values_b = metrics_by_run.get(scenario_b, {})
            for metric_name in ("annual_electricity", "annual_gas"):
                if metric_name not in values_a or metric_name not in values_b:
                    continue
                value_a, unit = values_a[metric_name]
                value_b, _ = values_b[metric_name]
                delta = value_a - value_b
                pct = (delta / value_b * 100.0) if value_b else 0.0
                facts.append(
                    f"`{scenario_a}` versus `{scenario_b}` for `{metric_name}` is {delta:.1f} {unit} ({pct:+.2f}%)."
                )

        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=["DB: result_metrics", "DB: scenarios"],
        )

    def get_energy_comparison(
        self,
        question: str,
        scenario_a: str,
        scenario_b: str,
    ) -> KnowledgePacket | None:
        rows = self.query_all(
            """
            SELECT run_id, metric_name, metric_value, metric_unit
            FROM result_metrics
            WHERE run_id IN (?, ?)
              AND metric_name IN ('annual_electricity', 'annual_gas')
            ORDER BY metric_name, run_id
            """,
            (scenario_a, scenario_b),
        )
        if not rows:
            return None

        by_metric: dict[str, dict[str, tuple[float, str]]] = {}
        for row in rows:
            by_metric.setdefault(str(row["metric_name"]), {})[str(row["run_id"])] = (
                float(row["metric_value"]),
                str(row["metric_unit"]),
            )

        facts: list[str] = []
        for metric_name, values in by_metric.items():
            if scenario_a in values:
                value_a, unit_a = values[scenario_a]
                facts.append(
                    f"Scenario `{scenario_a}` has `{metric_name}` = {value_a:.2f} {unit_a}."
                )
            if scenario_b in values:
                value_b, unit_b = values[scenario_b]
                facts.append(
                    f"Scenario `{scenario_b}` has `{metric_name}` = {value_b:.2f} {unit_b}."
                )
            if scenario_a in values and scenario_b in values:
                value_a, unit_a = values[scenario_a]
                value_b, _ = values[scenario_b]
                delta = value_b - value_a
                facts.append(
                    f"For `{metric_name}`, `{scenario_b}` minus `{scenario_a}` = {delta:.2f} {unit_a}."
                )

        if not facts:
            return None

        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=["DB: result_metrics"],
        )

    def get_ttl_summary(self, question: str) -> KnowledgePacket:
        rows = self.query_ttl(
            """
            SELECT ?site ?building ?weather ?scenario WHERE {
              ?site a bot:Site ;
                    bot:hasBuilding ?building ;
                    ibe:hasWeatherLocation ?weather .
              ?model bem:hasSimulationScenario ?scenario ;
                     bem:representsBuilding ?building .
            }
            LIMIT 1
            """
        )
        if rows:
            row = rows[0]
            facts = [
                f"TTL site node is `{row.site.split('#')[-1]}`.",
                f"TTL building node is `{row.building.split('#')[-1]}`.",
                f"TTL weather node is `{row.weather.split('#')[-1]}`.",
                f"TTL scenario node is `{row.scenario.split('#')[-1]}`.",
            ]
        else:
            ttl = self.ttl_text()
            site_match = re.search(r"sb:(\w+)\s+a\s+bot:Site", ttl)
            building_match = re.search(r"bot:hasBuilding\s+sb:(\w+)", ttl)
            weather_match = re.search(r"ibe:hasWeatherLocation\s+sb:(\w+)", ttl)
            scenario_match = re.search(r"bem:hasSimulationScenario\s+sb:(\w+)", ttl)
            facts = [
                f"TTL site node is `{site_match.group(1) if site_match else 'unknown'}`.",
                f"TTL building node is `{building_match.group(1) if building_match else 'unknown'}`.",
                f"TTL weather node is `{weather_match.group(1) if weather_match else 'unknown'}`.",
                f"TTL baseline scenario node is `{scenario_match.group(1) if scenario_match else 'unknown'}`.",
            ]
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[f"TTL: {self.ttl_path.relative_to(PROJECT_DIR)}"],
        )

    def get_ttl_shading_summary(self, question: str) -> KnowledgePacket | None:
        rows = self.query_ttl(
            """
            SELECT ?label ?objectName ?objectType ?material ?transmittance WHERE {
              ?mapping a bem:ShadingMapping ;
                       rdfs:label ?label ;
                       bem:osmObjectName ?objectName ;
                       bem:osmObjectType ?objectType ;
                       bem:derivedFromContextSurface ?surface .
              ?surface ibe:hasOpticalProfile ?profile .
              OPTIONAL { ?profile ibe:materialName ?material . }
              OPTIONAL { ?profile ibe:transmittance ?transmittance . }
            }
            ORDER BY ?objectName
            LIMIT 8
            """
        )
        if not rows:
            return None
        facts = []
        for row in rows:
            material = str(row.material) if getattr(row, "material", None) else "unknown"
            trans = str(row.transmittance) if getattr(row, "transmittance", None) else "unknown"
            facts.append(
                f"Shading mapping `{row.objectName}` is `{row.objectType}` with material `{material}` and transmittance `{trans}`."
            )
        count_rows = self.query_ttl(
            """
            SELECT (COUNT(?mapping) AS ?count) WHERE {
              ?mapping a bem:ShadingMapping .
            }
            """
        )
        if count_rows:
            facts.insert(0, f"TTL contains {count_rows[0].count} shading mappings.")
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[f"TTL: {self.ttl_path.relative_to(PROJECT_DIR)}", "TTL class: bem:ShadingMapping"],
        )

    def get_ttl_shading_for_model(self, question: str) -> KnowledgePacket | None:
        rows = self.query_ttl(
            """
            SELECT ?modelPath ?scenarioLabel ?objectName ?material WHERE {
              ?model a bem:OpenStudioModel ;
                     bem:modelPath ?modelPath ;
                     bem:hasSimulationScenario ?scenario .
              ?scenario bem:scenarioLabel ?scenarioLabel .
              ?mapping a bem:ShadingMapping ;
                       bem:osmObjectName ?objectName ;
                       bem:derivedFromContextSurface ?surface .
              ?surface ibe:hasOpticalProfile ?profile .
              OPTIONAL { ?profile ibe:materialName ?material . }
              FILTER(CONTAINS(LCASE(STR(?modelPath)), "framework_context_enriched"))
            }
            ORDER BY ?objectName
            LIMIT 8
            """
        )
        if not rows:
            return None
        first = rows[0]
        facts = [
            f"OpenStudio model path is `{first.modelPath}`.",
            f"Connected scenario label is `{first.scenarioLabel}`.",
        ]
        for row in rows[:6]:
            material = str(row.material) if getattr(row, "material", None) else "unknown"
            facts.append(
                f"Model-linked shading object `{row.objectName}` uses material `{material}`."
            )
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[f"TTL: {self.ttl_path.relative_to(PROJECT_DIR)}", "TTL model path filter: framework_context_enriched"],
        )

    def get_context_added_summary(self, question: str) -> KnowledgePacket | None:
        normalized = question.casefold()
        if any(token in normalized for token in ("세가지", "3개", "three", "all", "각 시나리오")):
            return self.get_all_context_comparison(question)
        if "manual_context_geometry" in normalized or "manual context" in normalized:
            return self.get_manual_context_added_summary(question)
        if "framework_context" in normalized or "framework context" in normalized:
            return self.get_framework_context_added_summary(question)
        return self.get_framework_context_added_summary(question)

    def count_osm_objects(self, osm_path: Path, object_name: str) -> int:
        if not osm_path.exists():
            return 0
        text = osm_path.read_text(encoding="utf-8", errors="ignore")
        return text.count(object_name)

    def get_manual_context_added_summary(self, question: str) -> KnowledgePacket | None:
        baseline_osm = PROJECT_DIR / "output" / "baseline_no_context.osm"
        manual_osm = PROJECT_DIR / "output" / "manual_context_geometry.osm"
        if not manual_osm.exists():
            return None
        baseline_count = self.count_osm_objects(baseline_osm, "OS:ShadingSurface,")
        manual_count = self.count_osm_objects(manual_osm, "OS:ShadingSurface,")
        group_count = self.count_osm_objects(manual_osm, "OS:ShadingSurfaceGroup,")
        added = manual_count - baseline_count
        facts = [
            f"Baseline OSM has {baseline_count} shading surfaces.",
            f"Manual context geometry OSM has {manual_count} shading surfaces.",
            f"Manual context geometry adds {added} shading surfaces relative to baseline.",
            f"Manual context geometry OSM has {group_count} shading surface groups.",
            "Manual context geometry is a practical manual geometry-only context model without enriched optical metadata."
        ]
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[
                "OSM: osm/baseline_no_context.osm",
                "OSM: osm/manual_context_geometry.osm",
            ],
        )

    def get_framework_context_added_summary(self, question: str) -> KnowledgePacket | None:
        ttl = self.ttl_text()
        if not ttl:
            return None
        shading_count = ttl.count(" a bem:ShadingMapping")
        context_count = ttl.count(" a ibe:ContextSurface")
        materials: list[str] = []
        for line in ttl.splitlines():
            if "ibe:materialName" in line and '"' in line:
                materials.append(line.split('"')[1])
        unique_materials = sorted(set(materials))
        if shading_count == 0 and context_count == 0:
            return None
        facts = [
            "Baseline scenario is modeled as no surrounding context.",
            f"Framework context scenario adds {shading_count} shading mappings in TTL.",
            f"Framework context scenario adds {context_count} context surfaces in TTL.",
        ]
        if unique_materials:
            facts.append(
                "Framework context materials in TTL are " + ", ".join(unique_materials) + "."
            )
        facts.append(
            "This means baseline has no added context objects, while framework_context includes geometry and material-level context information."
        )
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[f"TTL: {self.ttl_path.relative_to(PROJECT_DIR)}"],
        )

    def get_all_context_comparison(self, question: str) -> KnowledgePacket | None:
        baseline_osm = PROJECT_DIR / "output" / "baseline_no_context.osm"
        manual_osm = PROJECT_DIR / "output" / "manual_context_geometry.osm"
        framework_osm = PROJECT_DIR / "output" / "framework_context_enriched.osm"

        baseline_count = self.count_osm_objects(baseline_osm, "OS:ShadingSurface,")
        manual_count = self.count_osm_objects(manual_osm, "OS:ShadingSurface,")
        framework_count = self.count_osm_objects(framework_osm, "OS:ShadingSurface,")

        ttl = self.ttl_text()
        ttl_mapping_count = ttl.count(" a bem:ShadingMapping") if ttl else 0
        ttl_context_count = ttl.count(" a ibe:ContextSurface") if ttl else 0

        facts = [
            f"Scenario `baseline` has {baseline_count} shading surfaces in OSM.",
            f"Scenario `manual_context_geometry` has {manual_count} shading surfaces in OSM.",
            f"Scenario `framework_context` has {framework_count} shading surfaces in OSM.",
            f"`manual_context_geometry` adds {manual_count - baseline_count} shading surfaces relative to `baseline`.",
            f"`framework_context` adds {framework_count - baseline_count} shading surfaces relative to `baseline`.",
        ]
        if ttl_mapping_count:
            facts.append(
                f"`framework_context` has {ttl_mapping_count} shading mappings in TTL."
            )
        if ttl_context_count:
            facts.append(
                f"`framework_context` has {ttl_context_count} context surfaces in TTL."
            )
        facts.append(
            "`manual_context_geometry` is geometry-only manual context, while `framework_context` includes ontology-linked enriched context information."
        )
        return KnowledgePacket(
            question=question,
            facts=facts,
            evidence=[
                "OSM: osm/baseline_no_context.osm",
                "OSM: osm/manual_context_geometry.osm",
                "OSM: osm/framework_context_enriched.osm",
                f"TTL: {self.ttl_path.relative_to(PROJECT_DIR)}",
            ],
        )

    def gather_knowledge(self, prompt: str) -> KnowledgePacket | None:
        normalized = prompt.casefold()
        scenario_matches = self.detect_scenarios_in_prompt(prompt)
        asks_context_added = any(token in normalized for token in ("context", "주변", "맥락", "추가", "added")) and any(
            token in normalized for token in ("baseline", "framework_context", "framework context", "manual_context_geometry", "manual context", "비교", "얼마나", "세가지", "3개", "각 시나리오")
        )
        asks_energy = any(token in normalized for token in ("에너지", "energy", "소비", "electricity", "gas", "시뮬 결과", "전력", "가스", "사용량", "절감"))

        if any(token in normalized for token in ("shading", "shade", "차양", "차폐")):
            if any(token in normalized for token in ("bem_ontology_contexts", "framework_context", "framework_context_enriched")):
                return self.get_ttl_shading_for_model(prompt)
            return self.get_ttl_shading_summary(prompt)
        if asks_energy and asks_context_added:
            energy_packet: KnowledgePacket | None = None
            if any(token in normalized for token in ("각 시나리오", "전체", "비교표", "결과 표", "summary", "compare all", "비교")) and len(scenario_matches) < 2:
                energy_packet = self.get_all_energy_comparison(prompt)
            elif len(scenario_matches) >= 2:
                energy_packet = self.get_energy_comparison(
                    prompt,
                    scenario_matches[0],
                    scenario_matches[1],
                )
            elif len(scenario_matches) == 1:
                energy_packet = self.get_energy_summary_for_scenario(
                    prompt,
                    scenario_matches[0],
                )
            return merge_packets(prompt, self.get_context_added_summary(prompt), energy_packet)
        if asks_energy:
            if any(token in normalized for token in ("각 시나리오", "전체", "비교표", "결과 표", "summary", "compare all", "비교")) and len(scenario_matches) < 2:
                return self.get_all_energy_comparison(prompt)
            if len(scenario_matches) >= 2:
                return self.get_energy_comparison(
                    prompt,
                    scenario_matches[0],
                    scenario_matches[1],
                )
            if len(scenario_matches) == 1:
                return self.get_energy_summary_for_scenario(
                    prompt,
                    scenario_matches[0],
                )
        if asks_context_added:
            return self.get_context_added_summary(prompt)
        if any(token in normalized for token in ("ttl", "ontology", "graph")):
            return self.get_ttl_summary(prompt)
        if any(token in normalized for token in ("scenario list", "목록", "list", "status")):
            return self.get_scenario_list(prompt)
        if any(token in normalized for token in ("weather", "날씨", "epw")):
            return self.get_weather_summary(prompt)
        if any(token in normalized for token in ("baseline_no_context", "baseline", "model", "모델", "시나리오")):
            return self.get_baseline_summary(prompt)
        if any(token in normalized for token in ("load", "부하", "zone")):
            return self.get_peak_load_summary(prompt)
        if any(token in normalized for token in ("site", "building", "ttl seed")):
            return self.get_ttl_summary(prompt)
        if any(token in normalized for token in ("db", "database", "연결", "connected")):
            packet = self.get_connected_sources()
            packet.question = prompt
            return packet

        return None


def build_refusal_response() -> ChatResponse:
    return ChatResponse(
        body="주어진 TTL/DB 근거만으로는 답변할 수 없습니다.",
        evidence=["Grounding: no matching TTL/DB facts"],
        grounded=False,
    )


def answer_with_grounding(
    service: DataService,
    llm_client: LLMClient,
    prompt: str,
) -> ChatResponse:
    if Graph is None and any(
        token in prompt.casefold()
        for token in ("ttl", "ontology", "shading", "shade", "차양", "차폐")
    ):
        return ChatResponse(
            body="TTL SPARQL 질의를 위해 `rdflib`가 필요합니다. 현재 실행 환경에 `pip install rdflib` 후 다시 실행해 주세요.",
            evidence=[f"TTL: {service.ttl_path.relative_to(PROJECT_DIR)}"],
            grounded=False,
        )

    packet = service.gather_knowledge(prompt)
    if packet is None or not packet.has_facts:
        return build_refusal_response()

    if not llm_client.configured:
        return ChatResponse(
            body=(
                "LLM API 키가 설정되지 않았습니다. 환경변수 `LLM_API_KEY` 또는 "
                "`ANTHROPIC_API_KEY` 를 설정한 뒤 다시 실행해 주세요."
            ),
            evidence=packet.evidence,
            grounded=False,
        )

    try:
        body = llm_client.answer_from_grounding(packet)
    except Exception as exc:
        return ChatResponse(
            body=f"외부 LLM API 호출에 실패했습니다: {exc}",
            evidence=packet.evidence,
            grounded=False,
        )

    if not body:
        return build_refusal_response()

    return ChatResponse(body=body, evidence=packet.evidence, grounded=True)


class AppHandler(SimpleHTTPRequestHandler):
    service: DataService
    llm_client: LLMClient

    def __init__(self, *args: Any, directory: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(FRONTEND_DIR), **kwargs)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self.respond_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "llm_configured": self.llm_client.configured,
                    "llm_api_url": self.llm_client.api_url,
                    "llm_model": self.llm_client.model,
                },
            )
            return
        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/chat":
            self.respond_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self.respond_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON"})
            return

        prompt = str(payload.get("prompt", "")).strip()
        if not prompt:
            self.respond_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "Prompt is required"},
            )
            return

        response = answer_with_grounding(self.service, self.llm_client, prompt)
        self.respond_json(HTTPStatus.OK, response.as_dict())

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        return

    def respond_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    args = parse_args()
    load_dotenv(ENV_PATH)
    service = DataService(TTL_PATH, DB_PATH)
    llm_client = LLMClient()
    AppHandler.service = service
    AppHandler.llm_client = llm_client
    server = ThreadingHTTPServer((args.host, args.port), AppHandler)
    print(f"Serving frontend + API at http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
