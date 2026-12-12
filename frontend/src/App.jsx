import { useState } from 'react'
import ReplayPanel from './ReplayPanel.jsx'
import ServersPanel from './ServersPanel.jsx'
import SimulationPanel from './SimulationPanel.jsx'

export default function App() {
  // Goes up after every simulation run, so the replay panel loads the new run.jsonl
  const [runCount, setRunCount] = useState(0)

  return (
    <main>
      <h1>Load Balancer Simulation</h1>
      <ServersPanel />
      <SimulationPanel onRunFinished={() => setRunCount((count) => count + 1)} />
      <ReplayPanel runCount={runCount} />
    </main>
  )
}
