"""Neo4j connection and execution.

Written as if NEO4J_PASSWORD is filled in. If it is empty, or Neo4j
Desktop / fyp_trial is not running, methods raise PipelineError with
stage 'execution' (or return False for reachability) instead of
crashing the API at startup.
"""

from __future__ import annotations

import time
from typing import Any

from neo4j import GraphDatabase
from neo4j.exceptions import AuthError, ServiceUnavailable

from app.errors import PipelineError
from app.models import GraphEdge, GraphNode, GraphResult


class Neo4jGraph:
    def __init__(self, uri: str, username: str, password: str,
                 database: str = "neo4j", timeout_seconds: float = 15.0):
        self.uri = uri
        self.username = username
        self.password = password
        self.database = database
        self.timeout_seconds = timeout_seconds
        self._driver = None

    # -- connection -----------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.password)

    def _get_driver(self):
        if not self.configured:
            raise PipelineError(
                "configuration",
                "NEO4J_PASSWORD is empty in backend/.env. "
                "Fill it in (the password for the fyp_trial DBMS) and restart the backend.",
            )
        if self._driver is None:
            self._driver = GraphDatabase.driver(
                self.uri, auth=(self.username, self.password)
            )
        return self._driver

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None

    def reachable(self) -> bool:
        if not self.configured:
            return False
        try:
            self._get_driver().verify_connectivity()
            return True
        except Exception:
            return False

    # -- validation -----------------------------------------------------
    def explain(self, cypher: str) -> None:
        """Validate with EXPLAIN -- plans the query, does not run it.

        (The previous codebase validated by executing, so every query
        ran twice. This replaces that.)
        """
        try:
            with self._get_driver().session(database=self.database) as session:
                session.run(f"EXPLAIN {cypher}").consume()
        except PipelineError:
            raise
        except AuthError as exc:
            raise PipelineError(
                "execution",
                "Neo4j rejected the username/password in backend/.env.",
                cypher=cypher,
            ) from exc
        except ServiceUnavailable as exc:
            raise PipelineError(
                "execution",
                f"Cannot reach Neo4j at {self.uri}. Is Neo4j Desktop running "
                "with the fyp_trial DBMS started?",
                cypher=cypher,
            ) from exc
        except Exception as exc:  # Cypher syntax / semantic errors land here.
            raise PipelineError(
                "validation", f"Neo4j could not plan this Cypher: {exc}", cypher=cypher
            ) from exc

    # -- execution ------------------------------------------------------
    def run(self, cypher: str) -> tuple[list[dict[str, Any]], float]:
        """Execute read-only Cypher. Returns (rows, timing_ms)."""
        started = time.perf_counter()
        try:
            with self._get_driver().session(database=self.database) as session:
                result = session.run(cypher, timeout=self.timeout_seconds)
                rows = [
                    {key: _serialise(value) for key, value in record.items()}
                    for record in result
                ]
        except PipelineError:
            raise
        except AuthError as exc:
            raise PipelineError(
                "execution",
                "Neo4j rejected the username/password in backend/.env.",
                cypher=cypher,
            ) from exc
        except ServiceUnavailable as exc:
            raise PipelineError(
                "execution",
                f"Cannot reach Neo4j at {self.uri}. Is Neo4j Desktop running "
                "with the fyp_trial DBMS started?",
                cypher=cypher,
            ) from exc
        except Exception as exc:
            raise PipelineError(
                "execution", f"Neo4j execution failed: {exc}", cypher=cypher
            ) from exc
        timing_ms = (time.perf_counter() - started) * 1000.0
        return rows, timing_ms


# -- serialisation ------------------------------------------------------

def _serialise(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        return [_serialise(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _serialise(v) for k, v in value.items()}
    # Neo4j Node
    if hasattr(value, "labels") and hasattr(value, "items"):
        return {
            "_kind": "node",
            "element_id": getattr(value, "element_id", str(getattr(value, "id", ""))),
            "labels": sorted(value.labels),
            "properties": {k: _serialise(v) for k, v in value.items()},
        }
    # Neo4j Relationship
    if hasattr(value, "type") and hasattr(value, "items") and hasattr(value, "start_node"):
        return {
            "_kind": "relationship",
            "element_id": getattr(value, "element_id", str(getattr(value, "id", ""))),
            "type": value.type,
            "start_element_id": getattr(value.start_node, "element_id", None),
            "end_element_id": getattr(value.end_node, "element_id", None),
            "properties": {k: _serialise(v) for k, v in value.items()},
        }
    # Neo4j Path
    if hasattr(value, "nodes") and hasattr(value, "relationships"):
        return {
            "_kind": "path",
            "nodes": [_serialise(node) for node in value.nodes],
            "relationships": [_serialise(rel) for rel in value.relationships],
        }
    return str(value)


def extract_graph(rows: list[dict[str, Any]]) -> GraphResult:
    """Collect deduplicated nodes/edges from serialised result rows.

    Entities are deduplicated by entity_id when present (name is not
    unique), otherwise by Neo4j element id. Rows that only contain
    scalar properties produce an empty graph, and the frontend then
    shows the table / stat view instead.
    """
    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    element_to_node_id: dict[str, str] = {}

    def add_node(raw: dict) -> str:
        props = raw.get("properties", {}) or {}
        node_id = str(props.get("entity_id") or raw.get("element_id") or id(raw))
        element_id = raw.get("element_id")
        if element_id:
            element_to_node_id[str(element_id)] = node_id
        if node_id not in nodes:
            labels = raw.get("labels") or ["Entity"]
            nodes[node_id] = GraphNode(
                id=node_id, label=labels[0], properties=props
            )
        return node_id

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            kind = value.get("_kind")
            if kind == "node":
                add_node(value)
            elif kind == "relationship":
                source = element_to_node_id.get(str(value.get("start_element_id")))
                target = element_to_node_id.get(str(value.get("end_element_id")))
                if source and target:
                    edge_id = str(value.get("element_id") or f"{source}->{target}")
                    edges.setdefault(edge_id, GraphEdge(
                        id=edge_id, source=source, target=target,
                        type=str(value.get("type") or "RELATIONSHIP"),
                        properties=value.get("properties", {}) or {},
                    ))
            elif kind == "path":
                for node in value.get("nodes", []):
                    walk(node)
                for rel in value.get("relationships", []):
                    walk(rel)
            else:
                for item in value.values():
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    # Nodes first, so relationship endpoints can be resolved.
    for row in rows:
        walk(row)
    for row in rows:
        walk(row)

    return GraphResult(nodes=list(nodes.values()), edges=list(edges.values()))
