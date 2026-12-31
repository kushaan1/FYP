"""Actual Text2Cypher model, run locally through Ollama.

This connects to Neo4j's fine-tuned Text2Cypher model
(neo4j/text-to-cypher-Gemma-3-4B-Instruct-2025.04.0, Gemma 3 4B
fine-tuned on ~35k schema+question -> Cypher pairs), served locally
by Ollama as:

    ollama pull ed-neo4j/t2c-gemma3-4b-it-q8_0-35k

No API key, no cloud call: the backend POSTs {schema, question} to
Ollama on localhost and gets Cypher back. Crucially for the FYP,
this service ONLY generates Cypher -- it never executes it. The
generated query still passes through the read-only guard, EXPLAIN
validation, and the optimiser seam in pipeline.py before execution,
exactly like the local-rule and OpenAI generators. That intercept
point is what neo4j-graphrag's Text2CypherRetriever does not give
you (it generates and executes internally).

Setup on the Mac:
    1. Install Ollama (https://ollama.com/download)
    2. ollama pull ed-neo4j/t2c-gemma3-4b-it-q8_0-35k   (~4-5 GB)
    3. Ollama serves on http://127.0.0.1:11434 by default.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

from app.errors import PipelineError
from app.schema_context import schema_prompt_text

DEFAULT_MODEL = "ed-neo4j/t2c-gemma3-4b-it-q8_0-35k"

# Prompt shape the fine-tuned model was trained on: instruction +
# schema + question, Cypher out. Kept explicit so the baseline is
# reproducible and citable in the FYP report.
USER_INSTRUCTION = """Generate a Neo4j Cypher query to answer the question using the schema below.
Return only the Cypher query, with no explanation and no markdown fences.
Use only the labels, relationship types and properties in the schema.
The query must be read-only (MATCH ... RETURN) and include LIMIT {limit} unless it is a count.

Schema:
{schema}

Question: {question}
Cypher:"""


def extract_cypher(raw: str) -> str:
    """Pull the Cypher statement out of a model response.

    Fine-tuned models usually return bare Cypher, but they sometimes
    wrap it in a code fence or add a leading sentence. Take the
    fenced block if present, else from the first MATCH/WITH/CALL.
    The read-only guard downstream still has the final say.
    """
    text = (raw or "").strip()
    # Live finding 2026-12-31: the model sometimes emits literal
    # backslash-n instead of newlines, which then hides RETURN from
    # the guard. Unescape before extracting.
    text = text.replace("\\n", "\n").replace("\\t", "\t")
    fenced = re.search(r"```(?:cypher)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    match = re.search(r"\b(MATCH|WITH|CALL|OPTIONAL\s+MATCH)\b", text, re.IGNORECASE)
    if match:
        text = text[match.start():].strip()
    # Drop any trailing prose after the statement's final line.
    lines = []
    for line in text.splitlines():
        if lines and line.strip() and not re.match(
            r"(MATCH|OPTIONAL|WHERE|WITH|RETURN|ORDER|LIMIT|SKIP|UNWIND|CALL|AND|OR|\)|\]|\}|,)",
            line.strip(),
            re.IGNORECASE,
        ):
            break
        lines.append(line)
    return "\n".join(lines).strip().rstrip(";")


def _ns_to_ms(value) -> float | None:
    return round(value / 1e6, 1) if isinstance(value, (int, float)) else None


class OllamaText2Cypher:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model_name: str = DEFAULT_MODEL,
        timeout_seconds: float = 120.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        # Audit details of the most recent generation (prompt, raw
        # model output, Ollama timing/token stats). Read by the
        # pipeline after generate_cypher() and written to the audit
        # log; None until the first call.
        self.last_audit: dict | None = None

    # -- availability -----------------------------------------------------
    def status(self, timeout: float = 2.0) -> dict:
        """{reachable, model_available, models} -- never raises."""
        try:
            with urllib.request.urlopen(
                f"{self.base_url}/api/tags", timeout=timeout
            ) as response:
                data = json.loads(response.read().decode("utf-8"))
        except Exception:
            return {"reachable": False, "model_available": False, "models": []}
        models = [m.get("name", "") for m in data.get("models", [])]
        available = any(
            name == self.model_name
            or name.split(":")[0] == self.model_name.split(":")[0]
            for name in models
        )
        return {"reachable": True, "model_available": available, "models": models}

    # -- generation ---------------------------------------------------------
    def generate_cypher(
        self, question: str, limit: int = 25
    ) -> tuple[str, str, list[str]]:
        prompt = USER_INSTRUCTION.format(
            schema=schema_prompt_text(), question=question, limit=int(limit)
        )
        payload = json.dumps(
            {
                "model": self.model_name,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "options": {"temperature": 0},
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise PipelineError(
                "generation",
                f"Ollama returned HTTP {exc.code} for model "
                f"'{self.model_name}': {detail}. If the model is not "
                f"downloaded yet, run: ollama pull {self.model_name}",
            ) from exc
        except Exception as exc:
            raise PipelineError(
                "configuration",
                f"Cannot reach Ollama at {self.base_url}. Install Ollama, "
                f"make sure it is running, then run: "
                f"ollama pull {self.model_name}  ({exc})",
            ) from exc

        raw = (data.get("message") or {}).get("content") or ""
        self.last_audit = {
            "model": data.get("model", self.model_name),
            "prompt": prompt,
            "raw_model_output": raw,
            "generation_ms": round((time.perf_counter() - started) * 1000, 1),
            # Ollama reports durations in nanoseconds.
            "ollama": {
                "done_reason": data.get("done_reason"),
                "total_ms": _ns_to_ms(data.get("total_duration")),
                "load_ms": _ns_to_ms(data.get("load_duration")),
                "prompt_eval_count": data.get("prompt_eval_count"),
                "prompt_eval_ms": _ns_to_ms(data.get("prompt_eval_duration")),
                "eval_count": data.get("eval_count"),
                "eval_ms": _ns_to_ms(data.get("eval_duration")),
            },
        }
        cypher = extract_cypher(raw)
        if not cypher:
            raise PipelineError(
                "generation",
                "The Text2Cypher model did not return a Cypher query.",
            )
        warnings = [
            f"Generated by Neo4j's fine-tuned Text2Cypher model "
            f"({self.model_name}) running locally via Ollama. "
            "Unoptimised baseline -- the optimiser seam still applies "
            "before execution."
        ]
        explanation = (
            "Schema + question sent to the fine-tuned Text2Cypher model; "
            "returned Cypher is shown untouched as generated_cypher."
        )
        return cypher, explanation, warnings
