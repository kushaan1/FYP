"""LLM calls: Text2Cypher generation, one repair attempt, and the
natural-language answer.

Written as if OPENAI_API_KEY is filled in. If it is empty, every
method raises PipelineError with the correct stage, so the rest of
the pipeline and the interface can be built and tested around it.
"""

from __future__ import annotations

import json
from typing import Any

from app.errors import PipelineError
from app.schema_context import schema_prompt_text


class LLMService:
    def __init__(self, api_key: str, model_name: str, timeout_seconds: float = 45.0):
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self._client = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _get_client(self, stage: str):
        if not self.configured:
            raise PipelineError(
                "configuration",
                "OPENAI_API_KEY is empty in backend/.env. "
                "Fill it in and restart the backend to enable "
                "natural-language to Cypher conversion.",
            )
        if self._client is None:
            # Imported lazily so the API starts (and /health works)
            # even before dependencies / keys are in place.
            from openai import OpenAI

            self._client = OpenAI(api_key=self.api_key, timeout=self.timeout_seconds)
        return self._client

    def _chat_json(self, stage: str, system: str, user: str) -> dict[str, Any]:
        client = self._get_client(stage)
        try:
            response = client.chat.completions.create(
                model=self.model_name,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
            content = response.choices[0].message.content or "{}"
            return json.loads(content)
        except PipelineError:
            raise
        except Exception as exc:
            raise PipelineError(stage, f"LLM call failed: {exc}") from exc  # type: ignore[arg-type]

    # -- Stage 1: natural language -> unoptimised Cypher -----------------
    def generate_cypher(self, question: str, limit: int) -> tuple[str, str | None]:
        system = (
            "You convert natural-language questions about a corporate "
            "ownership/control graph into a single read-only Neo4j Cypher query. "
            "Reply with JSON only: {\"cypher\": \"...\", \"explanation\": \"one sentence\"}. "
            "Do not optimise for indirect/ultimate ownership beyond what the "
            "question literally asks -- this is the unoptimised baseline.\n\n"
            + schema_prompt_text()
        )
        user = f"Question: {question}\nUse LIMIT {int(limit)} unless the question asks for a count."
        data = self._chat_json("generation", system, user)
        cypher = str(data.get("cypher") or "").strip()
        if not cypher:
            raise PipelineError(
                "generation", "The LLM did not return a Cypher query."
            )
        explanation = data.get("explanation")
        return cypher, str(explanation) if explanation else None

    def repair_cypher(self, question: str, cypher: str, error: str,
                      limit: int) -> tuple[str, str | None]:
        """One repair attempt after validation fails."""
        system = (
            "You fix a read-only Neo4j Cypher query that failed validation. "
            "Reply with JSON only: {\"cypher\": \"...\", \"explanation\": \"one sentence\"}.\n\n"
            + schema_prompt_text()
        )
        user = (
            f"Question: {question}\n"
            f"Failed Cypher:\n{cypher}\n"
            f"Validation error: {error}\n"
            f"Use LIMIT {int(limit)} unless the question asks for a count."
        )
        data = self._chat_json("generation", system, user)
        fixed = str(data.get("cypher") or "").strip()
        if not fixed:
            raise PipelineError(
                "generation", "The LLM did not return a repaired Cypher query.",
                cypher=cypher,
            )
        explanation = data.get("explanation")
        return fixed, str(explanation) if explanation else None

    # -- Stage 4: rows -> natural-language answer ------------------------
    def summarise(self, question: str, cypher: str,
                  rows: list[dict[str, Any]]) -> str:
        system = (
            "You answer a question about a corporate ownership/control graph "
            "using ONLY the result rows provided. Rules: cite entity_id and "
            "relationship_id where relevant; never invent entities, "
            "percentages, or dates; percentages are on a 0-100 scale; if "
            "there are no rows, say so plainly and note that ownership "
            "percentages are sparse in this dataset. Reply with JSON only: "
            "{\"answer\": \"...\"}."
        )
        # Cap what is sent to the LLM; the full rows stay in the table.
        preview = rows[:25]
        user = (
            f"Question: {question}\n"
            f"Cypher that was executed:\n{cypher}\n"
            f"Row count: {len(rows)}\n"
            f"Rows (first {len(preview)}):\n{json.dumps(preview, default=str)[:12000]}"
        )
        data = self._chat_json("answer", system, user)
        answer = str(data.get("answer") or "").strip()
        if not answer:
            raise PipelineError("answer", "The LLM did not return an answer.")
        return answer
