"""Deterministic answer fallback.

Used when the LLM answer step is unavailable (e.g. OPENAI_API_KEY is
still empty) so the user still gets a truthful summary of what came
back, clearly labelled as such.
"""

from __future__ import annotations

from collections import Counter
from typing import Any


def deterministic_summary(question: str, rows: list[dict[str, Any]]) -> str:
    if not rows:
        return (
            "No rows were returned for this question. That may mean no "
            "matching entities/relationships exist, or that the relevant "
            "properties are sparse in this dataset (ownership percentages "
            "are present on only 92 of 7,498 source rows, and dates are "
            "often missing)."
        )

    if len(rows) == 1 and len(rows[0]) == 1:
        key, value = next(iter(rows[0].items()))
        return f"The result is {key} = {value}."

    relationship_types: Counter[str] = Counter()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            props = value.get("properties") if value.get("_kind") == "relationship" else value
            if isinstance(props, dict) and props.get("relationship_type"):
                relationship_types[str(props["relationship_type"])] += 1
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for row in rows:
        walk(row)

    parts = [f"Returned {len(rows)} row{'s' if len(rows) != 1 else ''}."]
    if relationship_types:
        breakdown = ", ".join(
            f"{name}: {count}" for name, count in relationship_types.most_common()
        )
        parts.append(f"Relationship types in the results: {breakdown}.")
    parts.append("See the table and graph below for the full results.")
    return " ".join(parts)
