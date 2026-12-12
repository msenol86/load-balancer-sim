import { useState } from 'react'
import { api, LATEST_RUN_URL } from './api.js'
import RequestsBox from './RequestsBox.jsx'

// Same names as StrategyName in engine/models.py
const STRATEGIES = ['fastest', 'best_fit', 'round_robin']

const SUMMARY_LABELS = {
  total_requests: 'Total requests',
  started: 'Started',
  finished: 'Finished',
  dropped: 'Dropped',
  avg_wait_ticks: 'Average wait (ticks)',
  p50_wait_ticks: 'p50 wait (ticks)',
  p95_wait_ticks: 'p95 wait (ticks)',
  max_wait_ticks: 'Max wait (ticks)',
  makespan_ticks: 'Makespan (ticks)',
}

// An empty input means "no limit", which the API expects as null
function toOptionalNumber(text) {
  return text === '' ? null : Number(text)
}

// onRunFinished is called after every successful run (the replay panel then loads the new run.jsonl)
export default function SimulationPanel({ onRunFinished }) {
  const [strategy, setStrategy] = useState(STRATEGIES[0])
  const [maxQueueLength, setMaxQueueLength] = useState('')
  const [maxWaitTicks, setMaxWaitTicks] = useState('')
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)

  async function runSimulation(event) {
    event.preventDefault()
    setError('')
    setRunning(true)
    try {
      const config = {
        strategy,
        max_queue_length: toOptionalNumber(maxQueueLength),
        max_wait_ticks: toOptionalNumber(maxWaitTicks),
      }
      setSummary(await api.runSimulation(config))
      onRunFinished()
    } catch (e) {
      setError(e.message)
      setSummary(null)
    } finally {
      setRunning(false)
    }
  }

  return (
    <section>
      <h2>Simulation</h2>
      <p>Input: requests.csv</p>
      <RequestsBox />
      <form onSubmit={runSimulation} className="row">
        <label>
          Strategy{' '}
          <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
            {STRATEGIES.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <input
          type="number"
          placeholder="Max queue length (empty = no limit)"
          value={maxQueueLength}
          onChange={(e) => setMaxQueueLength(e.target.value)}
        />
        <input
          type="number"
          placeholder="Max wait ticks (empty = no timeout)"
          value={maxWaitTicks}
          onChange={(e) => setMaxWaitTicks(e.target.value)}
        />
        <button type="submit" disabled={running}>
          {running ? 'Running…' : 'Run simulation'}
        </button>
      </form>

      {error && <p className="error">{error}</p>}

      {summary && (
        <>
          <table>
            <tbody>
              {Object.entries(SUMMARY_LABELS).map(([key, label]) => (
                <tr key={key}>
                  <th>{label}</th>
                  <td>{summary[key] ?? '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            <a href={LATEST_RUN_URL} download="run.jsonl">
              Download run.jsonl
            </a>
          </p>
        </>
      )}
    </section>
  )
}
