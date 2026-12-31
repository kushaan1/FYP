"""Verified graph schema, from SCHEMA.md (checked against Neo4j
fyp_trial on 2026-12-08).

This module is the single source of truth for:
  * the Text2Cypher prompt,
  * the answer-generation prompt,
  * GET /api/v1/schema.

Do not invent labels, types, or properties beyond what is listed
here. In particular: there is no :OWNS, no :Person, and :BRANCH
exists in the schema list but has 0 relationships -- never generate it.
"""

from __future__ import annotations

SCHEMA: dict = {
    "database": "neo4j",
    "dbms": "fyp_trial",
    "node_labels": [
        {
            "label": "Entity",
            "count": 12384,
            "properties": [
                {"name": "entity_id", "type": "STRING", "key": True,
                 "notes": "Unique identifier. Format: <jurisdiction_code>|<company_number>, e.g. us_de|2500734. Use this, not name, to identify an entity."},
                {"name": "name", "type": "STRING",
                 "notes": "Company name, e.g. CROWN CASTLE USA INC. NOT unique -- the same name appears for different entity_ids."},
                {"name": "company_number", "type": "STRING",
                 "notes": "e.g. 2500734, FB165643."},
                {"name": "jurisdiction_code", "type": "STRING",
                 "notes": "e.g. us_de, us_pa, us_sd."},
            ],
        }
    ],
    "relationship_types": [
        {
            "type": "RELATIONSHIP",
            "count": 6287,
            "from": "Entity",
            "to": "Entity",
            "properties": [
                {"name": "relationship_id", "type": "STRING"},
                {"name": "relationship_type", "type": "STRING",
                 "values": ["branch", "subsidiary", "share_parcel", "control_statement"],
                 "notes": "The kind of relationship is a property value, not a separate relationship type."},
                {"name": "start_date", "type": "STRING",
                 "notes": "YYYY-MM-DD string, e.g. 2012-12-31. Often missing."},
                {"name": "end_date", "type": "STRING",
                 "notes": "YYYY-MM-DD string. Often missing."},
                {"name": "min_share_ownership", "type": "NUMBER",
                 "notes": "Percent on a 0-100 scale (75 means 75%, not 0.75). Present on only 92 of 7498 source rows."},
                {"name": "max_share_ownership", "type": "NUMBER",
                 "notes": "Percent on a 0-100 scale."},
                {"name": "min_voting_rights", "type": "NUMBER",
                 "notes": "Percent on a 0-100 scale. Present on only 2 source rows."},
                {"name": "max_voting_rights", "type": "NUMBER",
                 "notes": "Percent on a 0-100 scale."},
            ],
        }
    ],
    "notes": [
        "All data nodes are :Entity and all data relationships are :RELATIONSHIP.",
        "BRANCH is listed by db.relationshipTypes() but has 0 relationships. Never generate :BRANCH.",
        "Ownership percentages are sparse: present on 92 of 7498 source rows. Voting rights on 2 rows.",
        "Dates are strings and are not present on every relationship. Temporal filters must handle missing dates.",
        "Multi-hop chains exist and mix relationship_type values, e.g. subsidiary then branch.",
    ],
    "sample_path": (
        "(CROWN CASTLE INTERNATIONAL CORP., us_de|2500734) "
        "-[:RELATIONSHIP {relationship_type: 'subsidiary', start_date: '2012-12-31'}]-> "
        "(CROWN CASTLE USA INC., us_pa|2174958) "
        "-[:RELATIONSHIP {relationship_type: 'branch', start_date: '2019-06-06'}]-> "
        "(CROWN CASTLE USA INC., us_sd|FB165643)"
    ),
}


def schema_prompt_text() -> str:
    """Compact, prompt-ready rendering of the schema above."""
    lines = [
        "Graph schema (Neo4j, database 'neo4j'):",
        "",
        "Node label: Entity (12,384 nodes)",
        "  - entity_id: STRING, unique key, format '<jurisdiction_code>|<company_number>' e.g. 'us_de|2500734'",
        "  - name: STRING, company name, NOT unique",
        "  - company_number: STRING",
        "  - jurisdiction_code: STRING e.g. 'us_de'",
        "",
        "Relationship type: RELATIONSHIP (6,287 relationships), Entity -> Entity",
        "  - relationship_id: STRING",
        "  - relationship_type: STRING, one of 'branch', 'subsidiary', 'share_parcel', 'control_statement'",
        "  - start_date: STRING 'YYYY-MM-DD', often missing",
        "  - end_date: STRING 'YYYY-MM-DD', often missing",
        "  - min_share_ownership / max_share_ownership: NUMBER, percent 0-100 (75 = 75%), sparse",
        "  - min_voting_rights / max_voting_rights: NUMBER, percent 0-100, very sparse",
        "",
        "Rules:",
        "- The only node label is Entity. The only relationship type to use is RELATIONSHIP.",
        "- Never use :BRANCH, :OWNS, :Person, :Organization, or any property not listed above.",
        "- Identify entities by entity_id, not by name alone.",
        "- Percentages compare on the 0-100 scale: >= 50 means at least 50%.",
        "- Dates are strings: compare as r.start_date >= '2020-01-01', and guard missing dates.",
        "- Read-only MATCH ... RETURN queries only. Always include a LIMIT.",
        "- Return named properties with clear aliases, e.g. a.name AS entity, a.entity_id AS entity_id.",
    ]
    return "\n".join(lines)
