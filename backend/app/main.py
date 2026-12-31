"""FastAPI entry point.

Endpoints:
  GET  /health              -- config + Neo4j reachability
  GET  /api/v1/health       -- same, under the API prefix
  GET  /api/v1/schema       -- verified schema (SCHEMA.md facts)
  POST /api/v1/text2cypher  -- natural language -> Cypher only, no execution
  POST /api/v1/query        -- natural language -> Cypher -> results -> answer
  POST /api/v1/cypher/run   -- re-run user-edited Cypher (read-only)

Generation modes (generation_mode on the request):
  local       -- deterministic rules, NO API key needed (UI default)
  text2cypher -- Neo4j fine-tuned Text2Cypher model via local Ollama
                 (ollama pull ed-neo4j/t2c-gemma3-4b-it-q8_0-35k)
  auto        -- LLM when OPENAI_API_KEY is set, otherwise local
  llm         -- OpenAI

The app starts even when OPENAI_API_KEY / NEO4J_PASSWORD are empty.
With generation_mode=local the only credential the pipeline needs
is the Neo4j password, for execution.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import audit
from app.config import settings
from app.cypher_guard import ensure_limit, ensure_read_only
from app.errors import PipelineError
from app.graph import Neo4jGraph
from app.llm_service import LLMService
from app.local_text2cypher import generate_cypher_local
from app.ollama_text2cypher import OllamaText2Cypher
from app.models import CypherRunRequest, HealthResponse, QueryRequest, QueryResponse
from app.pipeline import QueryPipeline
from app.schema_context import SCHEMA


@asynccontextmanager
async def lifespan(app: FastAPI):
    graph = Neo4jGraph(
        uri=settings.neo4j_uri,
        username=settings.neo4j_username,
        password=settings.neo4j_password,
        database=settings.neo4j_database,
        timeout_seconds=settings.neo4j_timeout_seconds,
    )
    llm = LLMService(
        api_key=settings.openai_api_key,
        model_name=settings.model_name,
        timeout_seconds=settings.llm_timeout_seconds,
    )
    text2cypher = OllamaText2Cypher(
        base_url=settings.ollama_base_url,
        model_name=settings.text2cypher_model,
        timeout_seconds=settings.text2cypher_timeout_seconds,
    )
    app.state.graph = graph
    app.state.llm = llm
    app.state.text2cypher = text2cypher
    app.state.pipeline = QueryPipeline(
        graph, llm, settings.neo4j_database, text2cypher=text2cypher
    )
    try:
        yield
    finally:
        graph.close()


app = FastAPI(title="FYP Graph Query API", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(PipelineError)
async def pipeline_error_handler(_request: Request, exc: PipelineError) -> JSONResponse:
    status = 503 if exc.stage in ("configuration", "execution") else 400
    return JSONResponse(status_code=status, content={"detail": exc.to_dict()})


def _health(request: Request) -> HealthResponse:
    graph: Neo4jGraph = request.app.state.graph
    missing = settings.missing_configuration()
    reachable = graph.reachable()
    # Local Text2Cypher needs no API key, so the service is fully
    # usable for NL -> Cypher -> results -> answer as soon as Neo4j
    # is configured and reachable. The LLM is optional.
    ollama = request.app.state.text2cypher.status()
    return HealthResponse(
        status="ok" if settings.neo4j_configured and reachable else "degraded",
        llm_configured=settings.llm_configured,
        local_text2cypher_available=True,
        text2cypher_model=settings.text2cypher_model,
        ollama_reachable=ollama["reachable"],
        text2cypher_model_available=ollama["model_available"],
        neo4j_configured=settings.neo4j_configured,
        neo4j_reachable=reachable,
        missing_configuration=missing,
    )


@app.get("/")
def root() -> dict:
    return {
        "status": "ok",
        "service": "fyp-graph-query",
        "endpoints": [
            "/health",
            "/api/v1/schema",
            "/api/v1/text2cypher",
            "/api/v1/query",
            "/api/v1/cypher/run",
        ],
    }


@app.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    return _health(request)


@app.get(f"{settings.api_prefix}/health", response_model=HealthResponse)
def api_health(request: Request) -> HealthResponse:
    return _health(request)


@app.get(f"{settings.api_prefix}/schema")
def schema() -> dict:
    return SCHEMA


@app.post(f"{settings.api_prefix}/text2cypher")
def text2cypher(payload: QueryRequest, request: Request) -> dict:
    """Natural language -> Cypher only. No Neo4j execution.

    This is the direct Text2Cypher access point: send a question,
    get the unoptimised Cypher back. With generation_mode=local
    (or auto with no API key) this needs no credentials at all.
    """
    llm: LLMService = request.app.state.llm
    use_llm = payload.generation_mode == "llm" or (
        payload.generation_mode == "auto" and llm.configured
    )
    if payload.generation_mode == "text2cypher":
        cypher, explanation, warnings = (
            request.app.state.text2cypher.generate_cypher(
                payload.question, payload.limit
            )
        )
        source = "text2cypher"
    elif use_llm:
        cypher, explanation = llm.generate_cypher(payload.question, payload.limit)
        source, warnings = "llm", []
    else:
        cypher, explanation, warnings = generate_cypher_local(
            payload.question, payload.limit
        )
        source = "local"
    validated = ensure_limit(ensure_read_only(cypher), payload.limit)
    audit.record({
        "endpoint": "/api/v1/text2cypher",
        "question": payload.question,
        "generation_mode": payload.generation_mode,
        "generation_source": source,
        "limit": payload.limit,
        "outcome": "ok",
        "generated_cypher": cypher,
        "executed_cypher": None,
        "warnings": warnings,
        **(dict(getattr(request.app.state.text2cypher, "last_audit", None) or {})
           if payload.generation_mode == "text2cypher" else {}),
    })
    return {
        "question": payload.question,
        "cypher": validated,
        "generated_cypher": cypher,
        "explanation": explanation,
        "generation_source": source,
        "optimised": False,
        "warnings": warnings,
    }


@app.post(f"{settings.api_prefix}/query", response_model=QueryResponse)
def run_query(payload: QueryRequest, request: Request) -> QueryResponse:
    pipeline: QueryPipeline = request.app.state.pipeline
    return pipeline.run_question(
        payload.question,
        limit=payload.limit,
        generation_mode=payload.generation_mode,
    )


@app.post(f"{settings.api_prefix}/cypher/run", response_model=QueryResponse)
def run_cypher(payload: CypherRunRequest, request: Request) -> QueryResponse:
    pipeline: QueryPipeline = request.app.state.pipeline
    return pipeline.run_cypher(payload.cypher, payload.question, limit=payload.limit)
