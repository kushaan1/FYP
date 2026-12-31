# FYP Graph Query — baseline (revamped 2026-12-12)

Natural language in, answer out, with every intermediate step visible:

```
Question
  -> Text2Cypher (unoptimised): local rules by default, no API key;
     LLM optional via generation_mode
  -> read-only validation (guard + EXPLAIN, one repair attempt)
  -> [optimiser seam: identity for now]
  -> Neo4j execution (fyp_trial)
  -> table / graph results
  -> natural-language answer (grounded in the rows)
```

SIERRA/PASCAL visualisation and the Domain-Aware Query Optimiser are
deliberately **not** in this baseline. The optimiser will replace
`apply_optimiser()` in `backend/app/pipeline.py`; nothing else in the
pipeline or the API contract needs to change.

## Graph

Verified against Neo4j `fyp_trial` / `neo4j` — see `SCHEMA.md`.

- 12,384 `:Entity` nodes, 6,287 `:RELATIONSHIP` relationships
- `entity_id` (`jurisdiction|company_number`) is the unique key; `name` is not unique
- `relationship_type` is a property: `branch | subsidiary | share_parcel | control_statement`
- Ownership/voting percentages are 0–100 numbers and sparse
- `start_date` / `end_date` are `YYYY-MM-DD` strings and often missing
- `:BRANCH` has 0 relationships and is never generated

## Setup

### 1. Fill in the two empty values

`backend/.env` (copy `backend/.env.example` if it does not exist):

```env
NEO4J_PASSWORD=
OPENAI_API_KEY=
```

Everything is coded as if they are filled in. With them empty, the
backend still starts, `GET /health` reports what is missing, and each
pipeline stage fails with a clear, stage-labelled error.

Start Neo4j Desktop and start the `fyp_trial` DBMS.

### 2. Ollama + Text2Cypher model (port 11434)

Install Ollama from https://ollama.com/download. The app runs the
server automatically; from a terminal the equivalent is:

```bash
ollama serve                                   # only if the app is not running
ollama pull ed-neo4j/t2c-gemma3-4b-it-q8_0-35k # one-time, ~4-5 GB
ollama ps                                      # check the model is loaded
tail -f ~/.ollama/logs/server.log              # server log
```

### 3. Backend (FastAPI, port 8000)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 4. Frontend (React/Vite, port 5173)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173

Daily restart (after first-time setup): start `fyp_trial` in Neo4j
Desktop, make sure Ollama is running, then in two terminals run
`uvicorn app.main:app --reload --port 8000` from `backend/` (with
`.venv` activated) and `npm run dev` from `frontend/`. The
`venv`/`pip install`/`npm install`/`ollama pull` steps are one-time.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health`, `GET /api/v1/health` | Local Text2Cypher availability, LLM/Neo4j configuration and reachability |
| `GET /api/v1/schema` | Verified schema facts from `SCHEMA.md` |
| `POST /api/v1/text2cypher` | `{question, limit, generation_mode}` → unoptimised Cypher only, no execution, no key needed in local mode |
| `POST /api/v1/query` | `{question, limit, generation_mode}` → answer, generated + executed Cypher, generation_source, timing, table rows, graph nodes/edges, warnings |
| `POST /api/v1/cypher/run` | Re-run user-edited Cypher (read-only only) |

Errors return `{"detail": {"stage": "...", "message": "...", "cypher": "..."}}`
where stage is one of `generation`, `validation`, `execution`,
`answer`, `configuration`.

## Layout

```
backend/
  app/
    config.py          .env settings (keys/passwords empty by default)
    schema_context.py  verified schema + prompt text (from SCHEMA.md)
    llm_service.py     Text2Cypher, one repair attempt, answer generation
    cypher_guard.py    read-only check, LIMIT handling
    graph.py           Neo4j driver, EXPLAIN validation, execution, graph extraction
    pipeline.py        end-to-end flow + optimiser seam
    answer.py          deterministic answer fallback
    models.py          API contract
    main.py            FastAPI endpoints
  tests/test_pipeline.py
frontend/
  src/
    App.jsx            question, stages, answer, Cypher editor, results
    api.js             backend client with stage-labelled errors
    GraphView.jsx     Cytoscape results graph
    ResultsTable.jsx  table / scalar / empty states
    styles.css
data/schema.cypher     documented graph model (not run automatically)
SCHEMA.md              verified schema, source of truth
```

## Tests

```bash
cd backend
python -m pytest tests -q
```

No API key, password, or running Neo4j is required — the tests use
fake LLM/Neo4j implementations.


## Text2Cypher without an API key

`generation_mode` on `/api/v1/query` and `/api/v1/text2cypher`:

- `local` (UI default) — deterministic rule-based Text2Cypher in
  `backend/app/local_text2cypher.py`. No LLM, no API key, anywhere
  in the pipeline. The answer is a deterministic summary of the rows.
- `auto` — LLM when `OPENAI_API_KEY` is configured, otherwise local.
- `llm` — OpenAI Text2Cypher; requires the key.

The local generator is deliberately unoptimised: "who ultimately
controls X?" becomes a direct one-hop incoming query and does not
expand indirect control. That rewrite is the optimiser's job.

Example, Cypher only, no credentials at all:

```bash
curl -X POST http://localhost:8000/api/v1/text2cypher \
  -H 'Content-Type: application/json' \
  -d '{"question": "Who ultimately controls Crown Castle USA Inc. (us_sd|FB165643)?", "generation_mode": "local"}'
```


## Actual Text2Cypher model (Neo4j fine-tuned, via Ollama)

There is no single hosted "Text2Cypher API". The real options are:

1. **Neo4j's fine-tuned open models** — Gemma 3 4B / 27B fine-tuned on
   ~35k schema+question -> Cypher pairs, on Hugging Face as
   `neo4j/text-to-cypher-Gemma-3-4B-Instruct-2025.04.0`. Run locally
   through Ollama (this is what `generation_mode=text2cypher` uses):

   ```bash
   # install Ollama from https://ollama.com/download, then:
   ollama pull ed-neo4j/t2c-gemma3-4b-it-q8_0-35k
   ```

   The backend sends `{schema, question}` to
   `http://127.0.0.1:11434/api/chat` and receives Cypher only.
   Execution still goes through the read-only guard, EXPLAIN
   validation and the optimiser seam — the model never touches Neo4j.
2. **neo4j-graphrag `Text2CypherRetriever`** — Neo4j's official
   Python package, but it is a wrapper around an LLM *you* supply
   (OpenAI / Anthropic / Ollama / ...) and it generates **and
   executes** internally, so there is no clean intercept point for
   an optimiser between generation and execution. Not used here,
   for exactly that reason.
3. **LangChain `GraphCypherQAChain`** — same wrapper pattern, same
   intercept problem.
4. **Vertex AI Model Garden** — the same Gemma 3 Text2Cypher models
   deployed to a Google Cloud endpoint. Works, but needs a GCP
   project and billing; pointless when the 4B runs on a MacBook.

For the FYP, (1) is the right baseline generator: a real,
citable, off-the-shelf Text2Cypher model, reproducible offline,
with `generated_cypher` preserved untouched for the optimiser to
rewrite. Compare it against `generation_mode=local` (deterministic
rules) on the same questions.


## Audit trail

Every question and Cypher run appends one JSON record to
`backend/logs/audit.jsonl` (override with `AUDIT_LOG_PATH` in
`backend/.env`): timestamp, question, generation mode/source, the
exact prompt sent to the Text2Cypher model, its raw output,
generated vs executed Cypher, warnings, row count,
generation/execution/total timings, Ollama token stats, and on
failure the stage, error and offending Cypher. Load it for
evaluation with `pd.read_json("backend/logs/audit.jsonl", lines=True)`.
