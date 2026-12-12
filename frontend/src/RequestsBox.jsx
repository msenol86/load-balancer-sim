import { useState } from 'react'
import { api } from './api.js'

// A button that shows the requests from requests.csv in a scrollable box right below it.
// The box stays empty (and hidden) until the button is pressed; pressing it again hides it.
export default function RequestsBox() {
  const [requests, setRequests] = useState(null) // null = box hidden
  const [error, setError] = useState('')

  async function toggle() {
    setError('')
    if (requests !== null) {
      setRequests(null)
      return
    }
    try {
      setRequests(await api.listRequests()) // load fresh each time, in case requests.csv changed
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <div>
      <button type="button" onClick={toggle}>
        {requests === null ? 'Show requests' : 'Hide requests'}
      </button>
      {error && <p className="error">{error}</p>}

      {requests !== null && (
        <div className="requests-box">
          <table>
            <thead>
              <tr>
                <th>Arrival tick (t)</th>
                <th>Request ID</th>
                <th>Work units</th>
                <th>Memory (MB)</th>
              </tr>
            </thead>
            <tbody>
              {requests.map((request) => (
                <tr key={request.request_id}>
                  <td>{request.t}</td>
                  <td>{request.request_id}</td>
                  <td>{request.work_units}</td>
                  <td>{request.mem_mb}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
