import ServersPanel from './ServersPanel.jsx'
import SimulationPanel from './SimulationPanel.jsx'

export default function App() {
  return (
    <main>
      <h1>Load Balancer Simulation</h1>
      <ServersPanel />
      <SimulationPanel />
    </main>
  )
}
