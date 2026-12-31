"""Baseline pipeline tests, with fake LLM / Neo4j.

Run from backend/:  python -m pytest tests -q
No API key, password, or running Neo4j is required.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.answer import deterministic_summary
from app.cypher_guard import ensure_limit, ensure_read_only
from app.errors import PipelineError
from app.graph import extract_graph
from app.pipeline import QueryPipeline


# -- cypher guard ---------------------------------------------------------

def test_read_only_accepts_match_return():
    cypher = ensure_read_only(
        "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity) RETURN a.name AS entity"
    )
    assert cypher.startswith("MATCH")


def test_read_only_rejects_writes():
    for bad in (
        "CREATE (a:Entity) RETURN a",
        "MATCH (a:Entity) DELETE a RETURN a",
        "MATCH (a:Entity) SET a.name = 'x' RETURN a",
    ):
        try:
            ensure_read_only(bad)
        except PipelineError as exc:
            assert exc.stage == "validation"
        else:  # pragma: no cover
            raise AssertionError(f"should have rejected: {bad}")


def test_ensure_limit_appends_once():
    assert ensure_limit("MATCH (a) RETURN a", 25).endswith("LIMIT 25")
    assert ensure_limit("MATCH (a) RETURN a LIMIT 5", 25).endswith("LIMIT 5")


# -- graph extraction -----------------------------------------------------

def test_extract_graph_deduplicates_by_entity_id():
    node = {
        "_kind": "node", "element_id": "4:1", "labels": ["Entity"],
        "properties": {"entity_id": "us_de|2500734", "name": "CROWN CASTLE INTERNATIONAL CORP."},
    }
    other = {
        "_kind": "node", "element_id": "4:2", "labels": ["Entity"],
        "properties": {"entity_id": "us_pa|2174958", "name": "CROWN CASTLE USA INC."},
    }
    rel = {
        "_kind": "relationship", "element_id": "5:1", "type": "RELATIONSHIP",
        "start_element_id": "4:1", "end_element_id": "4:2",
        "properties": {"relationship_type": "subsidiary", "start_date": "2012-12-31"},
    }
    graph = extract_graph([{"a": node, "r": rel, "b": other}, {"a": node}])
    assert {n.id for n in graph.nodes} == {"us_de|2500734", "us_pa|2174958"}
    assert len(graph.edges) == 1
    assert graph.edges[0].source == "us_de|2500734"
    assert graph.edges[0].target == "us_pa|2174958"


# -- deterministic answer ---------------------------------------------------

def test_deterministic_summary_empty_and_count():
    assert "No rows" in deterministic_summary("q", [])
    assert deterministic_summary("q", [{"total": 42}]) == "The result is total = 42."


# -- full pipeline with fakes ----------------------------------------------

class FakeGraph:
    database = "neo4j"

    def explain(self, cypher: str) -> None:
        if "BROKEN" in cypher:
            raise PipelineError("validation", "syntax error", cypher=cypher)

    def run(self, cypher: str):
        rows = [{
            "entity": "CROWN CASTLE USA INC.",
            "entity_id": "us_pa|2174958",
            "relationship_type": "subsidiary",
        }]
        return rows, 12.5


class FakeLLM:
    configured = True

    def generate_cypher(self, question: str, limit: int):
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity) "
            "RETURN b.name AS entity, b.entity_id AS entity_id, "
            "r.relationship_type AS relationship_type",
            "One-hop lookup (unoptimised baseline).",
        )

    def repair_cypher(self, question, cypher, error, limit):  # pragma: no cover
        raise AssertionError("repair should not be needed")

    def summarise(self, question, cypher, rows):
        return "Crown Castle USA Inc. (us_pa|2174958) is a subsidiary."


def test_pipeline_end_to_end_unoptimised():
    pipeline = QueryPipeline(FakeGraph(), FakeLLM(), database="neo4j")  # type: ignore[arg-type]
    response = pipeline.run_question("Who is connected to Crown Castle?", limit=25)
    assert response.optimised is False
    assert response.generated_cypher in response.executed_cypher
    assert "LIMIT 25" in response.executed_cypher
    assert response.row_count == 1
    assert "subsidiary" in response.answer
    assert response.timing_ms == 12.5


# -- local Text2Cypher (no API key) ---------------------------------------

from app.local_text2cypher import generate_cypher_local


def test_local_count_entities():
    cypher, _, _ = generate_cypher_local("How many entities are in the graph?")
    assert "count(a) AS entity_count" in cypher
    ensure_read_only(cypher)


def test_local_directly_connected_by_entity_id():
    cypher, _, _ = generate_cypher_local(
        "Which entities are directly connected to Crown Castle "
        "International Corp. (us_de|2500734)?"
    )
    assert "us_de|2500734" in cypher
    assert ":RELATIONSHIP" in cypher
    ensure_read_only(cypher)


def test_local_ownership_threshold():
    cypher, _, _ = generate_cypher_local(
        "List relationships where min_share_ownership is at least 50%"
    )
    assert "share_ownership >= 50" in cypher
    ensure_read_only(cypher)


def test_local_subsidiary_after_year():
    cypher, _, _ = generate_cypher_local(
        "Show subsidiary relationships that started after 2015-01-01."
    )
    assert "relationship_type = 'subsidiary'" in cypher
    assert "start_date" in cypher
    ensure_read_only(cypher)


def test_local_ultimate_control_is_one_hop_baseline():
    cypher, _, warnings = generate_cypher_local(
        "Who ultimately controls Crown Castle USA Inc. in South Dakota "
        "(us_sd|FB165643)?"
    )
    assert "us_sd|FB165643" in cypher
    assert "*1.." not in cypher and "*" not in cypher.split("RETURN")[0]
    assert any("one-hop" in w for w in warnings)
    ensure_read_only(cypher)


def test_pipeline_local_mode_needs_no_llm():
    class ExplodingLLM:
        configured = False

        def generate_cypher(self, *args):
            raise AssertionError("LLM must not be called in local mode")

        def summarise(self, *args):
            raise AssertionError("LLM must not be called in local mode")

    pipeline = QueryPipeline(FakeGraph(), ExplodingLLM(), "neo4j")
    result = pipeline.run_question(
        "How many entities are in the graph?", generation_mode="local"
    )
    assert result.generation_source == "local"
    assert result.optimised is False
    assert result.answer


# -- actual Text2Cypher model via Ollama (mocked, no download) ------------

from app.ollama_text2cypher import OllamaText2Cypher, extract_cypher


def test_extract_cypher_fenced_and_prose():
    assert extract_cypher(
        "```cypher\nMATCH (a:Entity) RETURN a LIMIT 5\n```"
    ) == "MATCH (a:Entity) RETURN a LIMIT 5"
    assert extract_cypher(
        "Here is the query:\nMATCH (a:Entity) RETURN a LIMIT 5\nHope that helps"
    ) == "MATCH (a:Entity) RETURN a LIMIT 5"


def test_ollama_text2cypher_generate_mocked(monkeypatch):
    import io
    import json as _json
    import urllib.request

    def fake_urlopen(request, timeout=None):
        payload = _json.loads(request.data.decode())
        assert payload["model"] == "ed-neo4j/t2c-gemma3-4b-it-q8_0-35k"
        prompt = payload["messages"][0]["content"]
        assert "RELATIONSHIP" in prompt and "ultimately controls" in prompt
        body = _json.dumps({
            "message": {"content": "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity) "
                                    "WHERE b.entity_id = 'us_sd|FB165643' "
                                    "RETURN a, r, b LIMIT 25"}
        }).encode()
        return io.BytesIO(body)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    cypher, _, warnings = OllamaText2Cypher().generate_cypher(
        "Who ultimately controls Crown Castle USA Inc. (us_sd|FB165643)?"
    )
    assert "us_sd|FB165643" in cypher
    ensure_read_only(cypher)
    assert any("Text2Cypher model" in w for w in warnings)


def test_pipeline_text2cypher_mode():
    class FakeText2Cypher:
        def generate_cypher(self, question, limit):
            return (
                "MATCH (a:Entity) RETURN count(a) AS entity_count",
                "model output",
                ["model warning"],
            )

    class ExplodingLLM:
        configured = False

        def generate_cypher(self, *args):
            raise AssertionError("OpenAI must not be called")

        def summarise(self, *args):
            raise AssertionError("OpenAI must not be called")

    pipeline = QueryPipeline(
        FakeGraph(), ExplodingLLM(), "neo4j", text2cypher=FakeText2Cypher()
    )
    result = pipeline.run_question(
        "How many entities?", generation_mode="text2cypher"
    )
    assert result.generation_source == "text2cypher"
    assert result.optimised is False


def test_extract_cypher_literal_newlines():
    # Exact shape returned live by the model on 2026-12-31.
    raw = (
        "MATCH (e:Entity {entity_id: 'us_sd|FB165643'})"
        "-[r:RELATIONSHIP*1..]->(controlling:Entity)"
        "\\nRETURN controlling.name AS controller\\nLIMIT 1"
    )
    cypher = extract_cypher(raw)
    assert "\\n" not in cypher
    ensure_read_only(cypher)


def test_audit_trail_records_run(tmp_path, monkeypatch):
    import json as _json

    from app import audit

    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(log))
    audit.record({"endpoint": "/api/v1/query", "question": "q", "outcome": "ok"})
    lines = log.read_text().strip().splitlines()
    assert len(lines) == 1
    entry = _json.loads(lines[0])
    assert entry["question"] == "q"
    assert entry["timestamp"] and entry["request_id"]
