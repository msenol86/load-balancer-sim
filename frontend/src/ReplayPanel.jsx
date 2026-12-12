import { useEffect, useMemo, useRef, useState } from 'react'
import { fetchLatestRun } from './api.js'
import { buildReplay, describeEvent, parseRunJsonl, requestColor, stateAt } from './replay.js'

// Milliseconds per tick while playing
const SPEEDS = { '0.5x': 2000, '1x': 1000, '2x': 500, '4x': 250 }

// Replays the latest run.jsonl tick by tick. `runCount` changes after every new simulation run,
// which makes this panel load the new run.
export default function ReplayPanel({ runCount }) {
  const [replay, setReplay] = useState(null)
  const [error, setError] = useState('')
  const [tick, setTick] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState('1x')

  // Load the latest run when the page opens and after every new run
  useEffect(() => {
    let ignore = false
    fetchLatestRun()
      .then((text) => {
        if (ignore) {
          return
        }
        setReplay(text === null ? null : buildReplay(parseRunJsonl(text)))
        setTick(0)
        setPlaying(false)
        setError('')
      })
      .catch((e) => !ignore && setError(e.message))
    return () => {
      ignore = true
    }
  }, [runCount])

  // While playing: move one tick forward after each interval, and stop at the last tick
  useEffect(() => {
    if (!playing) {
      return
    }
    const timer = setTimeout(() => {
      if (tick >= replay.lastTick) {
        setPlaying(false)
      } else {
        setTick(tick + 1)
      }
    }, SPEEDS[speed])
    return () => clearTimeout(timer)
  }, [playing, tick, speed, replay])

  // Keep the current tick's row visible inside the scrollable timeline. Only the table scrolls, not the page.
  const timelineRef = useRef(null)
  useEffect(() => {
    const container = timelineRef.current
    const row = container?.querySelector(`tr[data-tick="${tick}"]`)
    if (!row) {
      return
    }
    const headerHeight = container.querySelector('thead').offsetHeight // the sticky header covers this much
    const rowTop = row.offsetTop - headerHeight
    const rowBottom = row.offsetTop + row.offsetHeight
    if (rowTop < container.scrollTop) {
      container.scrollTop = rowTop
    } else if (rowBottom > container.scrollTop + container.clientHeight) {
      container.scrollTop = rowBottom - container.clientHeight
    }
  }, [tick, replay])

  // Queue length at every tick, for the "Waiting" column of the timeline
  const waitingPerTick = useMemo(() => {
    if (replay === null) {
      return []
    }
    return Array.from({ length: replay.lastTick + 1 }, (_, t) => stateAt(replay, t).waiting.length)
  }, [replay])

  if (error) {
    return (
      <section>
        <h2>Replay</h2>
        <p className="error">{error}</p>
      </section>
    )
  }
  if (replay === null) {
    return (
      <section>
        <h2>Replay</h2>
        <p>Run a simulation to replay it here.</p>
      </section>
    )
  }

  const ticks = Array.from({ length: replay.lastTick + 1 }, (_, t) => t)
  const state = stateAt(replay, tick)

  function goTo(t) {
    setPlaying(false)
    setTick(t)
  }

  function togglePlay() {
    if (!playing && tick >= replay.lastTick) {
      setTick(0) // pressing Play at the end starts over
    }
    setPlaying(!playing)
  }

  // The current tick is highlighted; later ticks are faded until the replay reaches them
  function tickClass(t) {
    if (t === tick) {
      return 'current'
    }
    return t > tick ? 'future' : ''
  }

  return (
    <section>
      <h2>Replay</h2>

      <div className="row">
        <button onClick={() => goTo(0)} disabled={tick === 0}>
          ⏮ Start
        </button>
        <button onClick={() => goTo(tick - 1)} disabled={tick === 0}>
          ◀ Prev
        </button>
        <button onClick={togglePlay}>{playing ? '⏸ Pause' : '▶ Play'}</button>
        <button onClick={() => goTo(tick + 1)} disabled={tick === replay.lastTick}>
          Next ▶
        </button>
        <input
          type="range"
          min={0}
          max={replay.lastTick}
          value={tick}
          onChange={(e) => goTo(Number(e.target.value))}
        />
        <label>
          Speed{' '}
          <select value={speed} onChange={(e) => setSpeed(e.target.value)}>
            {Object.keys(SPEEDS).map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <strong>
          Tick {tick} / {replay.lastTick}
        </strong>
      </div>

      {/* One row per tick, one column per server: runs can be long, but there are only a few servers */}
      <div className="timeline" ref={timelineRef}>
        <table>
          <thead>
            <tr>
              <th>Tick</th>
              {replay.serverIds.map((serverId) => (
                <th key={serverId}>{serverId}</th>
              ))}
              <th>Waiting</th>
            </tr>
          </thead>
          <tbody>
            {ticks.map((t) => (
              <tr key={t} data-tick={t} className={tickClass(t)} onClick={() => goTo(t)}>
                <th>{t}</th>
                {replay.serverIds.map((serverId) => {
                  const request = replay.timeline[serverId][t]
                  return (
                    <td key={serverId} style={request ? { background: requestColor(request) } : undefined}>
                      {request?.id ?? ''}
                    </td>
                  )
                })}
                <td>{waitingPerTick[t] || ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="replay-state">
        <div>
          <h3>Servers after tick {tick}</h3>
          <ul>
            {replay.serverIds.map((serverId) => {
              const request = state.runningOn[serverId]
              return (
                <li key={serverId}>
                  {serverId}:{' '}
                  {request ? (
                    <span className="chip" style={{ background: requestColor(request) }}>
                      {request.id} (until tick {request.finished})
                    </span>
                  ) : (
                    'idle'
                  )}
                </li>
              )
            })}
          </ul>
        </div>
        <div>
          <h3>Waiting queue</h3>
          {state.waiting.length === 0 ? (
            <p>empty</p>
          ) : (
            <ol>
              {state.waiting.map((request) => (
                <li key={request.id}>
                  <span className="chip" style={{ background: requestColor(request) }}>
                    {request.id}
                  </span>{' '}
                  arrived at tick {request.arrived}
                </li>
              ))}
            </ol>
          )}
        </div>
        <div>
          <h3>Events at tick {tick}</h3>
          {state.events.length === 0 ? (
            <p>none</p>
          ) : (
            <ol>
              {state.events.map((event, index) => (
                <li key={index}>{describeEvent(event)}</li>
              ))}
            </ol>
          )}
        </div>
      </div>
    </section>
  )
}
