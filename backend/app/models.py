"""API request/response models.

The response contract is deliberately explicit about every stage of
the pipeline, so the frontend can render each one separately and the
optimiser can later be inserted without changing the contract:
`generated_cypher` is always the unoptimised LLM output, and
`executed_cypher` is what actually ran (identical until the
optimiser exists).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

GenerationMode = Literal["local", "text2cypher", "auto", "llm"]


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, description="Natural-language question")
    limit: int = Field(default=25, ge=1, le=200)
    # local       = deterministic rules, no API key.
    # text2cypher = Neo4j fine-tuned model via local Ollama, no API key.
    # llm         = OpenAI. auto = LLM when a key is configured, else local.
    generation_mode: GenerationMode = Field(default="auto")


class CypherRunRequest(BaseModel):
    """Re-run Cypher the user edited in the interface (still read-only)."""

    cypher: str = Field(..., min_length=1)
    question: str | None = Field(default=None, description="Original question, for the answer step")
    limit: int = Field(default=25, ge=1, le=200)


class TableResult(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)


class GraphNode(BaseModel):
    id: str
    label: str
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    type: str
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphResult(BaseModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class QueryResponse(BaseModel):
    question: str
    # Stage 1: unoptimised Cypher (local rules, LLM, or user's edited Cypher).
    generated_cypher: str
    cypher_explanation: str | None = None
    generation_source: Literal["local", "text2cypher", "llm", "edited"] = "local"
    # Stage 2: what actually executed. Identical to generated_cypher
    # until the optimiser is built -- that seam is pipeline.apply_optimiser.
    executed_cypher: str
    optimised: bool = False
    # Stage 3: execution outcome.
    execution_summary: str
    timing_ms: float
    row_count: int
    results: TableResult
    graph: GraphResult
    # Stage 4: natural-language answer, grounded in the rows above.
    answer: str
    warnings: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    service: str = "fyp-graph-query"
    llm_configured: bool
    local_text2cypher_available: bool = True
    text2cypher_model: str = ""
    ollama_reachable: bool = False
    text2cypher_model_available: bool = False
    neo4j_configured: bool
    neo4j_reachable: bool
    missing_configuration: list[str] = Field(default_factory=list)
