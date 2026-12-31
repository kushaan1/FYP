// API client for the FastAPI backend.
// Errors carry the pipeline stage (generation / validation /
// execution / answer / configuration) so the UI can show exactly
// where a request failed.

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(path, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
  } catch {
    throw {
      stage: 'execution',
      message:
        'Cannot reach the backend at http://localhost:8000. ' +
        'Start it with: uvicorn app.main:app --reload --port 8000',
      cypher: null,
    }
  }

  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = data.detail
    if (detail && typeof detail === 'object' && detail.stage) {
      throw detail
    }
    throw {
      stage: 'execution',
      message: typeof detail === 'string' ? detail : `Request failed (${response.status})`,
      cypher: null,
    }
  }
  return data
}

export function fetchHealth() {
  return request('/api/v1/health')
}

export function fetchSchema() {
  return request('/api/v1/schema')
}

export function askQuestion(question, limit = 25, generationMode = 'local') {
  return request('/api/v1/query', {
    method: 'POST',
    body: JSON.stringify({ question, limit, generation_mode: generationMode }),
  })
}

export function text2Cypher(question, limit = 25, generationMode = 'local') {
  return request('/api/v1/text2cypher', {
    method: 'POST',
    body: JSON.stringify({ question, limit, generation_mode: generationMode }),
  })
}

export function runEditedCypher(cypher, question, limit = 25) {
  return request('/api/v1/cypher/run', {
    method: 'POST',
    body: JSON.stringify({ cypher, question, limit }),
  })
}
