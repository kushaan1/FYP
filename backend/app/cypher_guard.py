"""Read-only guard for generated / user-edited Cypher.

This runs before Neo4j ever sees a query. It is a safety net, not a
full Cypher parser: anything that is not clearly a read-only
MATCH ... RETURN (optionally with WITH / WHERE / ORDER BY / LIMIT)
is rejected, with the stage labelled 'validation'.
"""

from __future__ import annotations

import re

from app.errors import PipelineError

_WRITE_CLAUSES = (
    "CREATE", "MERGE", "DELETE", "DETACH", "SET", "REMOVE",
    "DROP", "ALTER", "RENAME", "GRANT", "DENY", "REVOKE",
    "LOAD CSV", "CALL DB.", "CALL DBMS.", "CALL APOC.",
)

_FENCE_RE = re.compile(r"^```(?:cypher)?\s*|\s*```$", re.IGNORECASE)
_LIMIT_RE = re.compile(r"\bLIMIT\s+\d+\b", re.IGNORECASE)


def clean_cypher(raw: str) -> str:
    """Strip code fences / surrounding prose whitespace from LLM output."""
    text = (raw or "").strip()
    text = _FENCE_RE.sub("", text).strip()
    return text.rstrip(";").strip()


def ensure_read_only(cypher: str) -> str:
    """Return the cleaned query, or raise PipelineError('validation', ...)."""
    cleaned = clean_cypher(cypher)
    if not cleaned:
        raise PipelineError("validation", "Generated Cypher was empty.", cypher=cypher)

    upper = f" {cleaned.upper()} "
    for clause in _WRITE_CLAUSES:
        if f" {clause}" in upper or f"\n{clause}" in upper:
            raise PipelineError(
                "validation",
                f"Refused to run Cypher containing a write/admin clause: {clause.strip()}",
                cypher=cleaned,
            )

    if not re.search(r"\bMATCH\b", cleaned, re.IGNORECASE):
        raise PipelineError(
            "validation",
            "Generated Cypher does not contain a MATCH clause.",
            cypher=cleaned,
        )
    if not re.search(r"\bRETURN\b", cleaned, re.IGNORECASE):
        raise PipelineError(
            "validation",
            "Generated Cypher does not contain a RETURN clause.",
            cypher=cleaned,
        )
    # One statement only: no semicolon-separated second statement.
    if ";" in cleaned:
        raise PipelineError(
            "validation",
            "Only a single Cypher statement may be run at a time.",
            cypher=cleaned,
        )
    return cleaned


def ensure_limit(cypher: str, limit: int) -> str:
    """Append a LIMIT if the query does not already have one."""
    if _LIMIT_RE.search(cypher):
        return cypher
    return f"{cypher}\nLIMIT {int(limit)}"
