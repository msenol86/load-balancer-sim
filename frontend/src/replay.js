// Rebuilds what happened at every tick from the events in run.jsonl. Pure functions, no React.

export function parseRunJsonl(text) {
  return text
    .split('\n')
    .filter((line) => line.trim() !== '')
    .map((line) => JSON.parse(line))
}

// Collects, for every request, when it arrived, started, finished or was dropped, and on which server.
// Also builds the timeline: timeline[serverId][tick] = the request running on that server at that tick.
export function buildReplay(events) {
  const requestsById = new Map()
  for (const event of events) {
    if (!requestsById.has(event.request_id)) {
      // colorIndex follows the order in which requests first appear (their arrival order)
      requestsById.set(event.request_id, { id: event.request_id, colorIndex: requestsById.size })
    }
    const request = requestsById.get(event.request_id)
    if (event.event === 'REQUEST_ARRIVED') {
      request.arrived = event.t
    } else if (event.event === 'REQUEST_STARTED') {
      request.started = event.t
      request.serverId = event.server_id
    } else if (event.event === 'REQUEST_FINISHED') {
      request.finished = event.t
    } else if (event.event === 'REQUEST_DROPPED') {
      request.dropped = event.t
      request.dropReason = event.reason
    }
  }
  const requests = [...requestsById.values()]

  let lastTick = 0
  for (const event of events) {
    lastTick = Math.max(lastTick, event.t)
  }

  // Only servers that started at least one request appear (draining servers never do)
  const serverIds = [...new Set(events.filter((e) => e.server_id).map((e) => e.server_id))].sort()

  const timeline = {}
  for (const serverId of serverIds) {
    timeline[serverId] = []
  }
  for (const request of requests) {
    if (request.started === undefined) {
      continue
    }
    // A request occupies its server from its start tick up to, but not including, its finish tick
    for (let t = request.started; t < request.finished; t++) {
      timeline[request.serverId][t] = request
    }
  }

  return { events, requests, serverIds, lastTick, timeline }
}

// The state right after the events of tick t: what runs where, and who is waiting (in queue order).
export function stateAt(replay, t) {
  const runningOn = {}
  for (const serverId of replay.serverIds) {
    runningOn[serverId] = replay.timeline[serverId][t] ?? null
  }
  const waiting = replay.requests.filter(
    (request) =>
      request.arrived <= t &&
      !(request.started <= t) && // not started yet (also true when it never starts)
      !(request.dropped <= t), // not dropped yet
  )
  const events = replay.events.filter((event) => event.t === t)
  return { runningOn, waiting, events }
}

export function describeEvent(event) {
  switch (event.event) {
    case 'REQUEST_ARRIVED':
      return `${event.request_id} arrived`
    case 'REQUEST_STARTED':
      return `${event.request_id} started on ${event.server_id}`
    case 'REQUEST_FINISHED':
      return `${event.request_id} finished on ${event.server_id}`
    case 'REQUEST_DROPPED':
      return `${event.request_id} dropped (${event.reason})`
    default:
      return JSON.stringify(event)
  }
}

// A distinct, light background color for each request
export function requestColor(request) {
  return `hsl(${(request.colorIndex * 67) % 360} 70% 80%)`
}
