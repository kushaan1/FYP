import { useCallback, useEffect, useState } from 'react'
import { askQuestion, fetchHealth, fetchSchema, runEditedCypher } from './api.js'
import GraphView from './GraphView.jsx'
import ResultsTable from './ResultsTable.jsx'

// Real questions against the verified fyp_trial data.
// The last one is the known baseline failure: without the optimiser,
// a one-hop query misses indirect control. That is intentional for now.
const SAMPLE_QUESTIONS = [
  'Which entities are directly connected to Crown Castle International Corp. (us_de|2500734), and what type of relationship is each one?',
  'List relationships where min_share_ownership is at least 50%, with the entities on both sides.',
  'Show subsidiary relationships that started after 2015-01-01.',
  'How many entities are in the graph?',
  'Who ultimately controls Crown Castle USA Inc. in South Dakota (us_sd|FB165643)?',
]

const STAGES = [
  { id: 'generation', label: 'Generate Cypher' },
  { id: 'validation', label: 'Validate' },
  { id: 'execution', label: 'Execute on Neo4j' },
  { id: 'answer', label: 'Write answer' },
]

export default function App() {
  const [question, setQuestion] = useState(SAMPLE_QUESTIONS[0])
  const [limit, setLimit] = useState(25)
  // local = deterministic Text2Cypher in the backend, no API key.
  // auto = LLM if a key is configured, otherwise local. llm = OpenAI.
  const [generationMode, setGenerationMode] = useState('local')
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [editedCypher, setEditedCypher] = useState('')
  const [view, setView] = useState('table')
  const [selected, setSelected] = useState(null)
  const [history, setHistory] = useState([])
  const [health, setHealth] = useState(null)
  const [schema, setSchema] = useState(null)

  useEffect(() => {
    fetchHealth().then(setHealth).catch(() => setHealth(null))
    fetchSchema().then(setSchema).catch(() => setSchema(null))
  }, [])

  const applyResult = useCallback((data, askedQuestion) => {
    setResult(data)
    setEditedCypher(data.executed_cypher || data.generated_cypher || '')
    setSelected(null)
    setView(data.graph?.nodes?.length ? 'graph' : 'table')
    setHistory((previous) =>
      [{ question: askedQuestion, result: data }, ...previous].slice(0, 12),
    )
  }, [])

  async function handleAsk(event) {
    event.preventDefault()
    if (!question.trim() || running) return
    setRunning(true)
    setError(null)
    try {
      const data = await askQuestion(question.trim(), limit, generationMode)
      applyResult(data, question.trim())
    } catch (err) {
      setError(err)
      if (err?.cypher) setEditedCypher(err.cypher)
    } finally {
      setRunning(false)
      fetchHealth().then(setHealth).catch(() => {})
    }
  }

  async function handleRerun() {
    if (!editedCypher.trim() || running) return
    setRunning(true)
    setError(null)
    try {
      const data = await runEditedCypher(editedCypher.trim(), result?.question || question, limit)
      applyResult(data, result?.question || question)
    } catch (err) {
      setError(err)
    } finally {
      setRunning(false)
    }
  }

  const failedStage = error?.stage

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <h1>Ownership Graph</h1>
          <p>Ask in natural language. See the Cypher. Check the answer.</p>
        </div>

        <section className="side-section">
          <h2>System</h2>
          {health ? (
            <ul className="status-list">
              <li>
                <span className="dot ok" />
                Local rules available (no API key needed)
              </li>
              <li>
                <span className={health.llm_configured ? 'dot ok' : 'dot missing'} />
                LLM {health.llm_configured ? 'configured' : 'not configured (optional)'}
              </li>
              <li>
                <span className={health.text2cypher_model_available ? 'dot ok' : 'dot missing'} />
                Text2Cypher model{' '}
                {health.text2cypher_model_available
                  ? 'ready in Ollama'
                  : health.ollama_reachable
                    ? '— run: ollama pull ed-neo4j/t2c-gemma3-4b-it-q8_0-35k'
                    : '— Ollama not running'}
              </li>
              <li>
                <span className={health.neo4j_reachable ? 'dot ok' : 'dot missing'} />
                Neo4j{' '}
                {health.neo4j_reachable
                  ? 'connected (fyp_trial)'
                  : health.neo4j_configured
                    ? 'not reachable — is fyp_trial started?'
                    : '— NEO4J_PASSWORD empty'}
              </li>
            </ul>
          ) : (
            <p className="muted">Backend not reachable on :8000 yet.</p>
          )}
          {schema && (
            <p className="muted">
              {schema.node_labels[0].count.toLocaleString()} Entity nodes ·{' '}
              {schema.relationship_types[0].count.toLocaleString()} RELATIONSHIP edges
            </p>
          )}
        </section>

        <section className="side-section">
          <h2>Try asking</h2>
          <ul className="sample-list">
            {SAMPLE_QUESTIONS.map((sample) => (
              <li key={sample}>
                <button type="button" onClick={() => setQuestion(sample)}>
                  {sample}
                </button>
              </li>
            ))}
          </ul>
        </section>

        {history.length > 0 && (
          <section className="side-section">
            <h2>History</h2>
            <ul className="sample-list">
              {history.map((item, index) => (
                <li key={`${item.question}-${index}`}>
                  <button
                    type="button"
                    onClick={() => {
                      setQuestion(item.question)
                      setResult(item.result)
                      setEditedCypher(item.result.executed_cypher || '')
                      setError(null)
                    }}
                  >
                    {item.question}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>

      <main className="main">
        <form className="composer" onSubmit={handleAsk}>
          <label htmlFor="question">Your question</label>
          <textarea
            id="question"
            rows={3}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="e.g. Which entities does Crown Castle International Corp. control directly?"
          />
          <div className="composer-row">
            <label className="limit-label">
              Text2Cypher
              <select
                value={generationMode}
                onChange={(event) => setGenerationMode(event.target.value)}
              >
                <option value="local">Local rules — no API key</option>
                <option value="text2cypher">Text2Cypher model — Ollama, no API key</option>
                <option value="auto">Auto — LLM if configured</option>
                <option value="llm">LLM — needs OPENAI_API_KEY</option>
              </select>
            </label>
            <label className="limit-label">
              Max rows
              <input
                type="number"
                min="1"
                max="200"
                value={limit}
                onChange={(event) => setLimit(Number(event.target.value) || 25)}
              />
            </label>
            <button type="submit" className="primary" disabled={running}>
              {running ? 'Working…' : 'Ask'}
            </button>
          </div>
        </form>

        <ol className="stages" aria-label="Pipeline stages">
          {STAGES.map((stage) => (
            <li
              key={stage.id}
              className={
                failedStage === stage.id
                  ? 'stage failed'
                  : result && !running
                    ? 'stage done'
                    : running
                      ? 'stage active'
                      : 'stage'
              }
            >
              {stage.label}
            </li>
          ))}
          <li className="stage optimiser">Optimiser — not built yet</li>
        </ol>

        {error && (
          <section className="panel error-panel" role="alert">
            <h2>Failed at: {error.stage || 'execution'}</h2>
            <p>{error.message}</p>
            {error.cypher && <pre>{error.cypher}</pre>}
          </section>
        )}

        {result && (
          <>
            <section className="panel answer-panel">
              <h2>Answer</h2>
              <p className="answer-text">{result.answer}</p>
              <p className="muted">{result.execution_summary}</p>
              {result.warnings?.length > 0 && (
                <ul className="warnings">
                  {result.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              )}
            </section>

            <section className="panel">
              <div className="panel-head">
                <h2>Generated Cypher {result.optimised ? '(optimised)' : '(unoptimised baseline)'} — via {result.generation_source || 'local'}</h2>
                <button
                  type="button"
                  onClick={() => navigator.clipboard?.writeText(editedCypher)}
                >
                  Copy
                </button>
              </div>
              {result.cypher_explanation && (
                <p className="muted">{result.cypher_explanation}</p>
              )}
              <textarea
                className="cypher-editor"
                rows={6}
                value={editedCypher}
                onChange={(event) => setEditedCypher(event.target.value)}
                spellCheck={false}
              />
              <div className="composer-row">
                <span className="muted">Edit and re-run to verify the query by hand. Read-only only.</span>
                <button type="button" onClick={handleRerun} disabled={running}>
                  Re-run edited Cypher
                </button>
              </div>
            </section>

            <section className="panel">
              <div className="panel-head">
                <h2>Results — {result.row_count} row{result.row_count === 1 ? '' : 's'}</h2>
                <div className="tabs" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={view === 'table'}
                    className={view === 'table' ? 'tab selected' : 'tab'}
                    onClick={() => setView('table')}
                  >
                    Table
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={view === 'graph'}
                    className={view === 'graph' ? 'tab selected' : 'tab'}
                    onClick={() => setView('graph')}
                  >
                    Graph
                  </button>
                </div>
              </div>

              {view === 'table' ? (
                <ResultsTable results={result.results} />
              ) : (
                <GraphView graph={result.graph} onSelect={setSelected} />
              )}

              {selected && (
                <div className="inspector">
                  <h3>
                    {selected.kind === 'node' ? 'Entity' : 'Relationship'}: {selected.title}
                  </h3>
                  <p className="muted">{selected.id}</p>
                  <dl>
                    {Object.entries(selected.properties).map(([key, value]) => (
                      <div key={key}>
                        <dt>{key}</dt>
                        <dd>{String(value)}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              )}
            </section>
          </>
        )}

        {!result && !error && (
          <section className="panel empty-panel">
            <h2>How this works</h2>
            <p>
              Your question is converted to Cypher in the backend — by default
              with the local deterministic Text2Cypher generator, so no API
              key is needed — checked to be read-only, executed on Neo4j
              (fyp_trial), and the rows are turned back into a natural-language
              answer. The generated Cypher is always shown, so every answer can
              be checked. The optimiser is not built yet — indirect/ultimate
              ownership questions will show exactly where the baseline fails.
            </p>
          </section>
        )}
      </main>
    </div>
  )
}
