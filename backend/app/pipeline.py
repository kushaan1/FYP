"""End-to-end baseline pipeline.

    question
      -> generate_cypher        (local rules OR LLM, unoptimised)
      -> ensure_read_only       (guard)
      -> explain                (Neo4j validation, no execution)
      -> apply_optimiser        (SEAM: identity for now)
      -> execute                (Neo4j)
      -> extract_graph          (nodes/edges for visualisation)
      -> answer                 (LLM, with deterministic fallback)

Generation modes:
  local       -- deterministic rules in local_text2cypher.py, offline.
  text2cypher -- Neo4j fine-tuned Text2Cypher model via local Ollama
                 (ollama_text2cypher.py). No API key; generation only,
                 execution still goes through guard + optimiser seam.
  llm         -- OpenAI Text2Cypher (needs OPENAI_API_KEY).
  auto        -- LLM when a key is configured, otherwise local.

When the Domain-Aware Query Optimiser is built, it replaces
apply_optimiser() and nothing else in this file needs to change:
generated_cypher stays the untouched baseline, executed_cypher
becomes the rewritten query, and optimised flips to True.
"""

from __future__ import annotations

import time

from app import audit
from app.answer import deterministic_summary
from app.cypher_guard import ensure_limit, ensure_read_only
from app.errors import PipelineError
from app.graph import Neo4jGraph, extract_graph
from app.llm_service import LLMService
from app.local_text2cypher import generate_cypher_local
from app.ollama_text2cypher import OllamaText2Cypher
from app.models import GenerationMode, QueryResponse, TableResult


def apply_optimiser(cypher: str, question: str) -> tuple[str, bool, list[str]]:
    """Optimiser seam. Identity function until the optimiser exists.

    Returns (cypher_to_execute, optimised, warnings).
    """
    return cypher, False, []


class QueryPipeline:
    def __init__(self, graph: Neo4jGraph, llm: LLMService, database: str,
                 text2cypher: OllamaText2Cypher | None = None):
        self.graph = graph
        self.llm = llm
        self.database = database
        self.text2cypher = text2cypher or OllamaText2Cypher()

    # -- natural language in, answer out ---------------------------------
    def run_question(
        self,
        question: str,
        limit: int = 25,
        generation_mode: GenerationMode = "auto",
    ) -> QueryResponse:
        started = time.perf_counter()
        try:
            response = self._run_question(question, limit, generation_mode)
        except PipelineError as exc:
            audit.record({
                "endpoint": "/api/v1/query",
                "question": question,
                "generation_mode": generation_mode,
                "limit": limit,
                "outcome": "error",
                "error_stage": exc.stage,
                "error_message": exc.message,
                "generated_cypher": exc.cypher,
                **self._generation_audit(generation_mode),
                "total_ms": round((time.perf_counter() - started) * 1000, 1),
            })
            raise
        audit.record({
            "endpoint": "/api/v1/query",
            "question": question,
            "generation_mode": generation_mode,
            "generation_source": response.generation_source,
            "limit": limit,
            "outcome": "ok",
            "generated_cypher": response.generated_cypher,
            "executed_cypher": response.executed_cypher,
            "optimised": response.optimised,
            "warnings": response.warnings,
            "row_count": response.row_count,
            "execution_ms": response.timing_ms,
            "answer": response.answer,
            **self._generation_audit(generation_mode),
            "total_ms": round((time.perf_counter() - started) * 1000, 1),
        })
        return response

    def _generation_audit(self, generation_mode: str) -> dict:
        if generation_mode == "text2cypher":
            return dict(getattr(self.text2cypher, "last_audit", None) or {})
        return {}

    def _run_question(
        self,
        question: str,
        limit: int = 25,
        generation_mode: GenerationMode = "auto",
    ) -> QueryResponse:
        use_llm = generation_mode == "llm" or (
            generation_mode == "auto"
            and bool(getattr(self.llm, "configured", False))
        )

        if generation_mode == "text2cypher":
            generated, explanation, warnings = self.text2cypher.generate_cypher(
                question, limit
            )
            generation_source = "text2cypher"
        elif use_llm:
            generated, explanation = self.llm.generate_cypher(question, limit)
            generation_source = "llm"
            warnings = []
        else:
            generated, explanation, warnings = generate_cypher_local(
                question, limit
            )
            generation_source = "local"
            if generation_mode == "auto":
                warnings.append(
                    "No OPENAI_API_KEY configured, so generation_mode=auto "
                    "used the local Text2Cypher generator."
                )

        try:
            validated = self._validate(generated, limit)
        except PipelineError as first_error:
            if not use_llm:
                # Local/Text2Cypher output is the baseline under study;
                # if Neo4j rejects it, surface that plainly (with the
                # generated Cypher) instead of silently repairing it --
                # that failure is data for the optimiser evaluation.
                raise PipelineError(
                    first_error.stage,
                    first_error.message,
                    cypher=generated,
                ) from first_error
            # One repair attempt, feeding the validation error back.
            repaired, repair_explanation = self.llm.repair_cypher(
                question, generated, first_error.message, limit
            )
            warnings.append(
                "The first generated Cypher failed validation and was "
                f"repaired once. Original error: {first_error.message}"
            )
            generated, explanation = repaired, repair_explanation or explanation
            validated = self._validate(generated, limit)

        return self._execute_and_answer(
            question=question,
            generated_cypher=generated,
            validated_cypher=validated,
            explanation=explanation,
            warnings=warnings,
            generation_source=generation_source,
            use_llm_answer=use_llm,
        )

    # -- user-edited Cypher in, answer out --------------------------------
    def run_cypher(self, cypher: str, question: str | None,
                   limit: int = 25) -> QueryResponse:
        started = time.perf_counter()
        try:
            validated = self._validate(cypher, limit)
            response = self._execute_and_answer(
                question=question or "User-edited Cypher query",
                generated_cypher=cypher,
                validated_cypher=validated,
                explanation="Cypher edited and re-run from the interface.",
                warnings=[],
                generation_source="edited",
                use_llm_answer=bool(getattr(self.llm, "configured", False)),
            )
        except PipelineError as exc:
            audit.record({
                "endpoint": "/api/v1/cypher/run",
                "question": question,
                "generation_source": "edited",
                "limit": limit,
                "outcome": "error",
                "error_stage": exc.stage,
                "error_message": exc.message,
                "generated_cypher": exc.cypher or cypher,
                "total_ms": round((time.perf_counter() - started) * 1000, 1),
            })
            raise
        audit.record({
            "endpoint": "/api/v1/cypher/run",
            "question": question,
            "generation_source": "edited",
            "limit": limit,
            "outcome": "ok",
            "generated_cypher": response.generated_cypher,
            "executed_cypher": response.executed_cypher,
            "optimised": response.optimised,
            "warnings": response.warnings,
            "row_count": response.row_count,
            "execution_ms": response.timing_ms,
            "answer": response.answer,
            "total_ms": round((time.perf_counter() - started) * 1000, 1),
        })
        return response

    # -- internals ---------------------------------------------------------
    def _validate(self, cypher: str, limit: int) -> str:
        cleaned = ensure_read_only(cypher)
        with_limit = ensure_limit(cleaned, limit)
        self.graph.explain(with_limit)
        return with_limit

    def _execute_and_answer(self, *, question: str, generated_cypher: str,
                            validated_cypher: str, explanation: str | None,
                            warnings: list[str],
                            generation_source: str = "local",
                            use_llm_answer: bool = False) -> QueryResponse:
        executed_cypher, optimised, optimiser_warnings = apply_optimiser(
            validated_cypher, question
        )
        warnings = [*warnings, *optimiser_warnings]

        rows, timing_ms = self.graph.run(executed_cypher)
        columns = list(rows[0].keys()) if rows else []
        graph = extract_graph(rows)

        if use_llm_answer:
            try:
                answer = self.llm.summarise(question, executed_cypher, rows)
            except PipelineError as exc:
                warnings.append(
                    f"Natural-language answer unavailable ({exc.message}) "
                    "Showing a deterministic summary instead."
                )
                answer = deterministic_summary(question, rows)
        else:
            # Local mode: no LLM anywhere in the pipeline.
            answer = deterministic_summary(question, rows)

        return QueryResponse(
            question=question,
            generated_cypher=generated_cypher,
            cypher_explanation=explanation,
            generation_source=generation_source,  # type: ignore[arg-type]
            executed_cypher=executed_cypher,
            optimised=optimised,
            execution_summary=(
                f"Executed against Neo4j database '{self.database}' "
                f"in {timing_ms:.0f} ms and returned {len(rows)} "
                f"row{'s' if len(rows) != 1 else ''}."
            ),
            timing_ms=round(timing_ms, 2),
            row_count=len(rows),
            results=TableResult(columns=columns, rows=rows),
            graph=graph,
            answer=answer,
            warnings=warnings,
        )
