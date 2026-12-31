"""Local, deterministic Text2Cypher -- no API key, no LLM.

This exists so the full pipeline (natural language -> Cypher ->
Neo4j -> results -> natural-language answer) can be tested end to
end without OPENAI_API_KEY, and so there is a reproducible,
zero-cost baseline to compare against.

It is deliberately UNOPTIMISED, in exactly the sense the FYP needs:
it translates the question literally, one hop at a time. In
particular, "who ultimately controls X?" becomes a direct incoming
one-hop query -- it does NOT expand indirect control through
intermediate holding companies. Closing that gap is the job of the
Domain-Aware Query Optimiser (pipeline.apply_optimiser), not of
this generator.

Schema facts used (verified, see SCHEMA.md):
  (:Entity {entity_id, name, company_number, jurisdiction_code})
    -[:RELATIONSHIP {relationship_id, relationship_type,
                     start_date, end_date,
                     min/max_share_ownership,      -- 0-100 scale
                     min/max_voting_rights}]       -- 0-100 scale
  -> (:Entity)
relationship_type is a property: branch | subsidiary |
share_parcel | control_statement. There is no :BRANCH type.
"""

from __future__ import annotations

import re

KNOWN_NAMES = [
    "Crown Castle International Corp.",
    "Crown Castle International Corp",
    "Crown Castle USA Inc.",
    "Crown Castle USA Inc",
    "Crown Castle",
]

RELATIONSHIP_TYPES = {
    "subsidiary": "subsidiary",
    "subsidiaries": "subsidiary",
    "branch": "branch",
    "branches": "branch",
    "share parcel": "share_parcel",
    "share_parcel": "share_parcel",
    "control statement": "control_statement",
    "control_statement": "control_statement",
}

STOP_PHRASES = [
    "directly connected to",
    "connected to",
    "ultimately controls",
    "ultimately control",
    "controls",
    "control",
    "owns",
    "own",
    "subsidiaries of",
    "branches of",
    "relationships of",
    "relationship of",
    "owner of",
    "owners of",
    "parent of",
    "about",
    "for",
]


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _entity_id(question: str) -> str | None:
    match = re.search(r"\b([a-z]{2}(?:_[a-z]+)?\|[A-Za-z0-9]+)\b", question)
    return match.group(1) if match else None


def _clean_name(name: str) -> str:
    name = name.strip(" ?.!\"'`()")
    # "Crown Castle USA Inc. in South Dakota" -> "Crown Castle USA Inc."
    name = re.split(r"\s+in\s+(?:the\s+)?[A-Z]", name)[0]
    name = re.split(r"\s+(?:after|before|since|with|that|which)\s+", name)[0]
    return name.strip(" ?.!\"'`()")


def _entity_name(question: str) -> str | None:
    quoted = re.search(r"[\"“]([^\"”]{2,80})[\"”]", question)
    if quoted:
        return _clean_name(quoted.group(1))

    lower = question.lower()
    for known in KNOWN_NAMES:
        if known.lower() in lower:
            return known.rstrip(".")

    # "… controls Acme Holdings Ltd?" / "… connected to Acme Holdings?"
    for phrase in STOP_PHRASES:
        match = re.search(
            rf"\b{re.escape(phrase)}\s+(.+?)(?:\?|$)", question, re.IGNORECASE
        )
        if match:
            candidate = _clean_name(match.group(1))
            if candidate and candidate.lower() not in (
                "it", "them", "this", "that", "the company", "the entity",
            ):
                return candidate

    # Fallback: a capitalised phrase that is not the question word.
    for match in re.finditer(
        r"\b([A-Z][A-Za-z0-9&.'-]+(?:\s+(?:[A-Z][A-Za-z0-9&.'-]+|Inc\.?|Corp\.?|Ltd\.?|LLC|PLC)){1,5})",
        question,
    ):
        candidate = _clean_name(match.group(1))
        if candidate.split()[0].lower() not in (
            "which", "what", "who", "how", "show", "list", "find", "give",
        ):
            return candidate
    return None


def _entity_filter(var: str, question: str) -> tuple[str | None, str | None]:
    """WHERE fragment matching an entity by entity_id or name substring."""
    entity_id = _entity_id(question)
    if entity_id:
        return f"{var}.entity_id = '{_esc(entity_id)}'", entity_id
    name = _entity_name(question)
    if name:
        return (
            f"toLower({var}.name) CONTAINS toLower('{_esc(name)}')",
            name,
        )
    return None, None


def _relationship_type(question_lower: str) -> str | None:
    for phrase, value in RELATIONSHIP_TYPES.items():
        if phrase in question_lower:
            return value
    return None


def _year_filter(question_lower: str) -> tuple[str | None, str | None]:
    after_date = re.search(
        r"\b(?:after|since|from)\s+(\d{4}-\d{2}-\d{2})\b", question_lower
    )
    if after_date:
        date = after_date.group(1)
        return (
            f"r.start_date IS NOT NULL AND r.start_date > '{date}'",
            f"started after {date}",
        )
    before_date = re.search(r"\bbefore\s+(\d{4}-\d{2}-\d{2})\b", question_lower)
    if before_date:
        date = before_date.group(1)
        return (
            f"r.start_date IS NOT NULL AND r.start_date < '{date}'",
            f"started before {date}",
        )
    after = re.search(r"\b(?:after|since|from)\s+(\d{4})\b", question_lower)
    if after:
        year = after.group(1)
        return (
            f"r.start_date IS NOT NULL AND r.start_date > '{year}-12-31'",
            f"started after {year}",
        )
    before = re.search(r"\bbefore\s+(\d{4})\b", question_lower)
    if before:
        year = before.group(1)
        return (
            f"r.start_date IS NOT NULL AND r.start_date < '{year}-01-01'",
            f"started before {year}",
        )
    in_year = re.search(r"\bin\s+(\d{4})\b", question_lower)
    if in_year:
        year = in_year.group(1)
        return (
            f"r.start_date STARTS WITH '{year}-'",
            f"started in {year}",
        )
    return None, None


def _threshold(question_lower: str) -> float | None:
    match = re.search(
        r"(?:at least|>=|over|more than|above|minimum of)?\s*(\d+(?:\.\d+)?)\s*%",
        question_lower,
    )
    return float(match.group(1)) if match else None


def generate_cypher_local(
    question: str, limit: int = 25
) -> tuple[str, str, list[str]]:
    """Return (cypher, explanation, warnings). Always read-only."""
    q = question.strip()
    lower = q.lower()
    limit = max(1, min(int(limit), 200))
    warnings = [
        "Generated locally by deterministic rules (no LLM, no API key). "
        "This is the unoptimised baseline."
    ]

    # -- counts -----------------------------------------------------------
    if re.search(r"\bhow many\b.*\b(entities|companies|nodes)\b", lower) or (
        "count" in lower and "entit" in lower
    ):
        return (
            "MATCH (a:Entity) RETURN count(a) AS entity_count",
            "Counts every Entity node in the graph.",
            warnings,
        )
    if re.search(r"\bhow many\b.*\brelationships\b", lower) or (
        "count" in lower and "relationship" in lower
    ):
        return (
            "MATCH (:Entity)-[r:RELATIONSHIP]->(:Entity) "
            "RETURN count(r) AS relationship_count",
            "Counts every RELATIONSHIP relationship in the graph.",
            warnings,
        )

    rel_type = _relationship_type(lower)
    year_where, year_label = _year_filter(lower)
    threshold = _threshold(lower)

    # -- ownership / voting threshold --------------------------------------
    if threshold is not None and (
        "ownership" in lower or "own" in lower or "voting" in lower
        or "share" in lower or "control" in lower
    ):
        field = "voting_rights" if "voting" in lower else "share_ownership"
        value = int(threshold) if threshold == int(threshold) else threshold
        where = [
            f"(r.max_{field} >= {value} OR r.min_{field} >= {value})"
        ]
        if rel_type:
            where.append(f"r.relationship_type = '{rel_type}'")
        if year_where:
            where.append(year_where)
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity)\n"
            f"WHERE {' AND '.join(where)}\n"
            "RETURN a, r, b\n"
            f"LIMIT {limit}",
            f"Relationships whose {field.replace('_', ' ')} reaches at "
            f"least {value}% (percentages are on a 0-100 scale and are "
            "sparse in this dataset).",
            warnings,
        )

    entity_where_b, entity_label = _entity_filter("b", q)
    entity_where_a, _ = _entity_filter("a", q)

    # -- who controls / owns X (direct incoming, one hop) ------------------
    if re.search(
        r"\b(who|which entit\w+|what)\b.*\b(controls?|owns?|owner|parent)\b",
        lower,
    ) or "ultimately control" in lower or "ultimate owner" in lower:
        if "ultimate" in lower or "indirect" in lower:
            warnings.append(
                "Baseline limitation: this is a direct one-hop query only. "
                "Indirect/ultimate control through intermediate entities "
                "is NOT expanded -- that rewrite is the optimiser's job."
            )
        where = [entity_where_b] if entity_where_b else []
        if rel_type:
            where.append(f"r.relationship_type = '{rel_type}'")
        where_sql = f"\nWHERE {' AND '.join(where)}" if where else ""
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity)"
            f"{where_sql}\n"
            "RETURN a, r, b\n"
            f"LIMIT {limit}",
            "Direct incoming relationships to "
            + (f"'{entity_label}'" if entity_label else "the entity")
            + " (one hop, unoptimised).",
            warnings,
        )

    # -- what does X own / subsidiaries / branches of X (outgoing) ---------
    if re.search(r"\bwhat\b.*\b(does|do)\b.*\b(own|control)\b", lower) or (
        ("subsidiaries of" in lower or "branches of" in lower)
        and entity_where_a
    ):
        where = [entity_where_a] if entity_where_a else []
        if rel_type:
            where.append(f"r.relationship_type = '{rel_type}'")
        if year_where:
            where.append(year_where)
        where_sql = f"\nWHERE {' AND '.join(where)}" if where else ""
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity)"
            f"{where_sql}\n"
            "RETURN a, r, b\n"
            f"LIMIT {limit}",
            "Direct outgoing relationships from "
            + (f"'{entity_label}'" if entity_label else "the entity")
            + " (one hop, unoptimised).",
            warnings,
        )

    # -- relationship type and/or temporal listing --------------------------
    if rel_type or year_where:
        where = []
        if rel_type:
            where.append(f"r.relationship_type = '{rel_type}'")
        if year_where:
            where.append(year_where)
        if entity_where_a:
            where.append(f"({entity_where_a} OR {entity_where_b})")
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity)\n"
            f"WHERE {' AND '.join(where)}\n"
            "RETURN a, r, b\n"
            f"LIMIT {limit}",
            "Relationships"
            + (f" of type '{rel_type}'" if rel_type else "")
            + (f" that {year_label}" if year_label else "")
            + (f" involving '{entity_label}'" if entity_label else "")
            + ".",
            warnings,
        )

    # -- directly connected / neighbours / involving X ----------------------
    if entity_where_a and re.search(
        r"\b(connected|neighbours?|neighbors?|relationships?|related|linked)\b",
        lower,
    ):
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]-(b:Entity)\n"
            f"WHERE {entity_where_a}\n"
            "RETURN a, r, b\n"
            f"LIMIT {limit}",
            f"Entities directly connected to '{entity_label}' in either "
            "direction (one hop).",
            warnings,
        )

    # -- jurisdiction listing ------------------------------------------------
    jurisdiction = re.search(r"\b([a-z]{2}_[a-z]{2})\b", lower)
    if jurisdiction and ("entit" in lower or "compan" in lower):
        code = jurisdiction.group(1)
        return (
            "MATCH (a:Entity)\n"
            f"WHERE a.jurisdiction_code = '{code}'\n"
            "RETURN a\n"
            f"LIMIT {limit}",
            f"Entities registered in jurisdiction '{code}'.",
            warnings,
        )

    # -- generic listings ------------------------------------------------------
    if re.search(r"\b(list|show|find|give)\b.*\b(entities|companies)\b", lower):
        where_sql = f"\nWHERE {entity_where_a}" if entity_where_a else ""
        return (
            f"MATCH (a:Entity){where_sql}\nRETURN a\nLIMIT {limit}",
            "Lists entities"
            + (f" matching '{entity_label}'" if entity_label else "")
            + ".",
            warnings,
        )
    if re.search(r"\b(list|show|find|give)\b.*\brelationships?\b", lower):
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity)\n"
            "RETURN a, r, b\n"
            f"LIMIT {limit}",
            "Lists relationships in the graph.",
            warnings,
        )

    # -- fallback: entity mentioned, else a sample -----------------------------
    if entity_where_a:
        return (
            "MATCH (a:Entity)-[r:RELATIONSHIP]-(b:Entity)\n"
            f"WHERE {entity_where_a}\n"
            "RETURN a, r, b\n"
            f"LIMIT {limit}",
            f"Direct relationships involving '{entity_label}' "
            "(local fallback interpretation).",
            warnings,
        )

    warnings.append(
        "The local generator could not parse a specific intent from that "
        "question, so it returned a sample of relationships. Try naming "
        "an entity, a relationship type (branch/subsidiary), a year, or "
        "an ownership percentage -- or switch generation mode to LLM "
        "once an API key is configured."
    )
    return (
        "MATCH (a:Entity)-[r:RELATIONSHIP]->(b:Entity)\n"
        "RETURN a, r, b\n"
        f"LIMIT {limit}",
        "Sample of relationships (local fallback).",
        warnings,
    )
