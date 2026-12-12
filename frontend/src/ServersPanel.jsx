import { useEffect, useState } from 'react'
import { api } from './api.js'

// The editable settings of a server (everything except its id)
const SETTINGS = [
  { key: 'cpu_units_per_tick', label: 'CPU units / tick' },
  { key: 'mem_mb', label: 'Memory (MB)' },
  { key: 'rate_limit_per_sec', label: 'Rate limit / sec' },
]
const EMPTY_SERVER = { id: '', cpu_units_per_tick: '', mem_mb: '', rate_limit_per_sec: '' }

// Inputs hold text; the API expects numbers. Invalid values are reported back by the API (422).
function toSettings(form) {
  return Object.fromEntries(SETTINGS.map(({ key }) => [key, Number(form[key])]))
}

export default function ServersPanel() {
  const [servers, setServers] = useState([])
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(null) // copy of the server whose row is being edited
  const [newServer, setNewServer] = useState(EMPTY_SERVER)

  async function loadServers() {
    setServers(await api.listServers())
  }

  // Runs one API change, then reloads the list. Returns true if it worked.
  async function change(apiCall) {
    setError('')
    try {
      await apiCall()
      await loadServers()
      return true
    } catch (e) {
      setError(e.message)
      return false
    }
  }

  // Load the list once when the page opens. `ignore` drops a late answer if the component is already
  // gone (React's StrictMode runs effects twice in development).
  useEffect(() => {
    let ignore = false
    api
      .listServers()
      .then((list) => !ignore && setServers(list))
      .catch((e) => !ignore && setError(e.message))
    return () => {
      ignore = true
    }
  }, [])

  async function addServer(event) {
    event.preventDefault()
    const added = await change(() => api.createServer({ id: newServer.id, ...toSettings(newServer) }))
    if (added) {
      setNewServer(EMPTY_SERVER)
    }
  }

  async function saveEdit() {
    const saved = await change(() => api.updateServer(editing.id, toSettings(editing)))
    if (saved) {
      setEditing(null)
    }
  }

  async function deleteServer(id) {
    if (window.confirm(`Delete server ${id}?`)) {
      await change(() => api.deleteServer(id))
    }
  }

  async function resetServers() {
    if (window.confirm('Replace all servers with the default servers?')) {
      setEditing(null)
      await change(() => api.resetServers())
    }
  }

  return (
    <section>
      <h2>Servers</h2>
      {error && <p className="error">{error}</p>}

      <table>
        <thead>
          <tr>
            <th>ID</th>
            {SETTINGS.map(({ key, label }) => (
              <th key={key}>{label}</th>
            ))}
            <th></th>
          </tr>
        </thead>
        <tbody>
          {servers.map((server) =>
            editing?.id === server.id ? (
              <tr key={server.id}>
                <td>{server.id}</td>
                {SETTINGS.map(({ key }) => (
                  <td key={key}>
                    <input
                      type="number"
                      value={editing[key]}
                      onChange={(e) => setEditing({ ...editing, [key]: e.target.value })}
                    />
                  </td>
                ))}
                <td>
                  <button onClick={saveEdit}>Save</button>
                  <button onClick={() => setEditing(null)}>Cancel</button>
                </td>
              </tr>
            ) : (
              <tr key={server.id}>
                <td>{server.id}</td>
                <td>{server.cpu_units_per_tick}</td>
                <td>{server.mem_mb}</td>
                <td>
                  {server.rate_limit_per_sec}
                  {server.rate_limit_per_sec === 0 && ' (draining)'}
                </td>
                <td>
                  <button onClick={() => setEditing(server)}>Edit</button>
                  <button onClick={() => deleteServer(server.id)}>Delete</button>
                </td>
              </tr>
            ),
          )}
          {servers.length === 0 && (
            <tr>
              <td colSpan={5}>No servers. Add one below or reset to the defaults.</td>
            </tr>
          )}
        </tbody>
      </table>

      <form onSubmit={addServer} className="row">
        <input
          placeholder="ID"
          value={newServer.id}
          onChange={(e) => setNewServer({ ...newServer, id: e.target.value })}
        />
        {SETTINGS.map(({ key, label }) => (
          <input
            key={key}
            type="number"
            placeholder={label}
            value={newServer[key]}
            onChange={(e) => setNewServer({ ...newServer, [key]: e.target.value })}
          />
        ))}
        <button type="submit">Add server</button>
      </form>

      <button onClick={resetServers}>Reset to default servers</button>
    </section>
  )
}
