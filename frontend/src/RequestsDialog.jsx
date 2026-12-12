import { useRef, useState } from 'react'
import { api } from './api.js'

// A button that opens a modal with the requests from requests.csv.
// Uses the browser's <dialog> element: showModal() blocks the page behind it, and Esc closes it.
export default function RequestsDialog() {
  const dialogRef = useRef(null)
  const [requests, setRequests] = useState([])
  const [error, setError] = useState('')

  async function open() {
    setError('')
    try {
      setRequests(await api.listRequests()) // load fresh each time, in case requests.csv changed
    } catch (e) {
      setError(e.message)
    }
    dialogRef.current.showModal()
  }

  return (
    <>
      <button type="button" onClick={open}>
        Show requests
      </button>

      <dialog ref={dialogRef}>
        <h3>Requests ({requests.length})</h3>
        {error && <p className="error">{error}</p>}
        <div className="dialog-body">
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
        <button type="button" onClick={() => dialogRef.current.close()}>
          Close
        </button>
      </dialog>
    </>
  )
}
