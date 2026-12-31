# SCHEMA.md — fyp-graph-query (updated 2026-12-08)

Source of truth for the optimiser, the Text2Cypher prompt and the
PASCAL-style schema panel. Counts below are verified from the live
Neo4j Desktop instance. Names were filled in on 2026-12-08 from
`CALL db.labels()`, `CALL db.relationshipTypes()`,
`CALL db.propertyKeys()` and the count queries run in Neo4j Browser
(`fyp_trial`, database `neo4j`) — not guessed from the backend code,
which assumes `Entity` / `RELATIONSHIP`.

## Instance (verified 2026-12-05, schema names 2026-12-08)

- DBMS: `fyp_trial`, Neo4j 2026.07.1 Enterprise, last started
  2026-12-05 17:14 SGT
- Database: `neo4j` (plus `system`)
- Nodes: 12,384
- Relationships: 6,287
- Node labels: 3
- Relationship types: 2
- Property keys: 19
- Bolt: `bolt://localhost:7687` (default in `backend/app/config.py`),
  HTTP: 7474
- APOC, Bloom and GDS procedures allowlisted in `neo4j.conf`

## Source data

- `relationships.csv`: 7,498 rows — `branch` 6,769, `subsidiary` 637,
  `share_parcel` 90, `control_statement` 2
- 7,498 CSV rows vs 6,287 relationships in Neo4j: the 1,211-row gap
  matches the rows missing an endpoint company number.
- Share ownership percentages are present on only 92 of the 7,498
  rows; voting rights on only 2 rows. Treat ownership-threshold
  queries as sparse-data queries until the data is cleaned/enriched.

## Node labels (from `CALL db.labels()`, 2026-12-08)

| Label | Nodes | Notes |
| ----- | ----- | ----- |
| `Entity` | 12,384 | All data nodes. `MATCH (n) RETURN labels(n), count(*)` returned only `["Entity"]` — 12,384. |
| `_Bloom_Perspective_` | ? | Seen in the Browser `db.labels()` table. No nodes with this label appeared in the count query — verify whether it has 0 nodes in `neo4j` or lives elsewhere. Bloom system label, not a data label. |
| `_Bloom_Scene_` | ? | Same as above. Bloom system label, not a data label. |

## Relationship types (from `CALL db.relationshipTypes()`, 2026-12-08)

| Type | Relationships | Notes |
| ---- | ------------- | ----- |
| `RELATIONSHIP` | 6,287 | All relationships counted by `MATCH ()-[r]->() RETURN type(r), count(*)`. |
| `BRANCH` | 0 | Listed by `db.relationshipTypes()` (2 types total), but the count query returned only `RELATIONSHIP`. Confirmed 2026-12-08: no `BRANCH` relationships in the current data. Likely a leftover type token from an earlier import attempt. Do not use it in queries, and do not re-import to create it — see "What this file decides" below. |

Note: the CSV `relationship_type` values (`branch`, `subsidiary`,
`share_parcel`, `control_statement`) are stored as a *property*
(`relationship_type`) on `:RELATIONSHIP`, not as separate
relationship types in Neo4j.

## Property keys (from `CALL db.propertyKeys()`, 2026-12-08)

All 19 keys now identified. Confirmed 2026-12-08: key #1 is `id`.

| Property | Notes |
| -------- | ----- |
| `id` | First key in `db.propertyKeys()`. Likely an internal / imported identifier — confirm which nodes/relationships carry it before using it in queries. |
| `name` | Node property (e.g. "CROWN CASTLE INTERNATIONAL CORP."). **Not unique** — see sample path. Also a Bloom perspective property. |
| `data` | Likely a Bloom perspective property. |
| `nodes` | Likely a Bloom perspective property. |
| `relationships` | Likely a Bloom perspective property. |
| `style` | Likely a Bloom perspective property. |
| `visualisation` | Likely a Bloom perspective property. |
| `entity_key` | Listed as a property key, but not present on the sample nodes below — confirm where it is used before relying on it. |
| `relationship_id` | Data property, on `:RELATIONSHIP` (string, e.g. "1946417579"). |
| `entity_id` | Data property, on nodes. Format: `<jurisdiction_code>|<company_number>`, e.g. `us_de|2500734`. This is the unique entity identifier — use it, not `name`. |
| `company_number` | Data property, on nodes (string, e.g. "2500734", "FB165643"). |
| `jurisdiction_code` | Data property, on nodes (e.g. `us_de`, `us_pa`, `us_sd`). |
| `relationship_type` | Data property, on `:RELATIONSHIP` — values `branch` / `subsidiary` / `share_parcel` / `control_statement` (from the CSV). |
| `start_date` | Data property, on `:RELATIONSHIP`. String, `YYYY-MM-DD` format, e.g. "2012-12-31", "2019-06-06" — see sample path. Not present on every relationship. |
| `min_share_ownership` | Data property, on `:RELATIONSHIP`. Plain number, 0–100 scale (percent, not a 0–1 fraction) — see sample. |
| `max_share_ownership` | Data property, on `:RELATIONSHIP`. Plain number, 0–100 scale. |
| `min_voting_rights` | Data property, on `:RELATIONSHIP`. Plain number, 0–100 scale. |
| `max_voting_rights` | Data property, on `:RELATIONSHIP`. Plain number, 0–100 scale. |
| `end_date` | Data property, on `:RELATIONSHIP`. Not present on either sample below — dates are sparse. |

CSV columns that do *not* appear as Neo4j property keys here:
`number_of_shares`, `start_date_type`, `end_date_type`,
`oc_relationship_identifier`, `created_at`, `updated_at` — and the
CSV `percentage_min/max_share_ownership` columns were imported as
`min/max_share_ownership` (and voting rights likewise), confirmed
by the samples below.

## Sample relationship (verified 2026-12-08)

Query: `MATCH ()-[r:RELATIONSHIP]->() WHERE r.min_share_ownership IS NOT NULL RETURN r LIMIT 1;`

```json
{
  "type": "RELATIONSHIP",
  "relationship_id": "1946417579",
  "relationship_type": "control_statement",
  "min_share_ownership": 75,
  "max_share_ownership": 100,
  "min_voting_rights": 75,
  "max_voting_rights": 100
}
```

- Percentages / voting rights are plain numbers on a 0–100 scale
  (75 means 75%, not 0.75). Threshold queries should compare
  against 50 / 75 etc. on that scale, e.g. `r.min_share_ownership >= 50`.
- This sample has **no** `start_date` or `end_date` — dates are not
  present on every relationship, so temporal queries must handle
  missing dates (e.g. `r.start_date IS NOT NULL`).
- This is a `control_statement` — one of only 2 such rows in the
  CSV, and one of only 2 rows with voting rights — so it is not a
  typical relationship.

## Sample path (verified 2026-12-08)

Query: `MATCH p = (a:Entity)-[:RELATIONSHIP*2..4]->(b:Entity) RETURN p LIMIT 5;`
Returned a path of length 2:

```
(CROWN CASTLE INTERNATIONAL CORP., us_de|2500734)
  -[:RELATIONSHIP {relationship_type: "subsidiary", relationship_id: "620886068", start_date: "2012-12-31"}]->
(CROWN CASTLE USA INC., us_pa|2174958)
  -[:RELATIONSHIP {relationship_type: "branch", relationship_id: "665943287", start_date: "2019-06-06"}]->
(CROWN CASTLE USA INC., us_sd|FB165643)
```

What this proves:
- Multi-hop paths exist in the data, with mixed `relationship_type`
  values along a single path (`subsidiary` then `branch`). An
  ultimate-ownership query must not filter to one
  `relationship_type` only, or it will break real chains.
- `start_date` is a string in `YYYY-MM-DD` format
  ("2012-12-31", "2019-06-06"). No `end_date` on either hop.
- `name` is **not** a unique identifier: "CROWN CASTLE USA INC."
  appears twice in this one path, as two different entities
  (`us_pa|2174958` and `us_sd|FB165643`). Entity identity is
  `entity_id` (`<jurisdiction_code>|<company_number>`).
- Nodes in the path carry only `company_number`, `name`,
  `jurisdiction_code`, `entity_id` — no `entity_key` on these nodes.

## What this file decides

- The optimiser's R6 rule, the Text2Cypher prompt and the schema
  panel all read this file / the live schema endpoint. If a generated
  query uses a label, type or property not listed here, it is a
  mismatch to explain — never silently substitute another type.
- The backend code currently assumes a single `(:Entity)` label and a
  single `:RELATIONSHIP` type. That is now confirmed for the *data*
  nodes/relationships (12,384 `Entity` nodes, 6,287 `RELATIONSHIP`
  relationships). `BRANCH` exists in the schema list but has 0
  relationships, so it needs no optimiser rule and no re-import:
  re-importing to split `branch` rows into a separate `:BRANCH`
  type would change the graph model the optimiser was designed
  for (one type, with `relationship_type` as a property). Leave
  the import as it is; just do not generate `:BRANCH` in queries.
- `data/schema.cypher`, which still shows an unrelated
  Person/Organization/Team example, must be corrected before the
  optimiser rules are written.
