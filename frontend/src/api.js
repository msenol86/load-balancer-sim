// Calls to the FastAPI backend. Every URL starts with /api: the Vite dev server (and nginx in Docker)
// forwards those requests to the backend, so the browser only talks to one origin and CORS is not needed.

async function request(method, path, body) {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    throw new Error(await readErrorMessage(response))
  }
  if (response.status === 204) {
    return null // DELETE returns no body
  }
  return response.json()
}

// FastAPI errors look like {"detail": "text"}, or for invalid input (422) {"detail": [{"loc": [...], "msg": "..."}]}
async function readErrorMessage(response) {
  try {
    const data = await response.json()
    if (Array.isArray(data.detail)) {
      return data.detail.map((error) => `${error.loc.at(-1)}: ${error.msg}`).join('; ')
    }
    return data.detail ?? `${response.status} ${response.statusText}`
  } catch {
    return `${response.status} ${response.statusText}`
  }
}

export const api = {
  listServers: () => request('GET', '/servers'),
  createServer: (server) => request('POST', '/servers', server),
  updateServer: (id, settings) => request('PUT', `/servers/${encodeURIComponent(id)}`, settings),
  deleteServer: (id) => request('DELETE', `/servers/${encodeURIComponent(id)}`),
  resetServers: () => request('POST', '/servers/reset'),
  listRequests: () => request('GET', '/requests'),
  runSimulation: (config) => request('POST', '/simulations', config),
}

export const LATEST_RUN_URL = '/api/simulations/latest'

// The latest run.jsonl as text, or null if no simulation has been run yet (the API answers 404)
export async function fetchLatestRun() {
  const response = await fetch(LATEST_RUN_URL)
  if (response.status === 404) {
    return null
  }
  if (!response.ok) {
    throw new Error(await readErrorMessage(response))
  }
  return response.text()
}
