import { useCallback, useEffect, useState } from 'react'
import { Comparison } from './Comparison'
import { clockText, send, useLive, type LonLat, type World } from './live'
import { ReliefMap } from './ReliefMap'
import { SosInbox } from './SosInbox'
import { WeatherCard } from './WeatherCard'

const SPEEDS = [1, 2, 4]
const ITEM = { water: 'water', food: 'food', medicine: 'medicine' }

export function App() {
  const { world, connected, busy, onTick } = useLive()
  const [drawing, setDrawing] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [inbox, setInbox] = useState(() => window.innerWidth >= 1200 || window.innerWidth <= 820)
  const [comparing, setComparing] = useState(false)
  const [focus, setFocus] = useState<{ at: LonLat } | null>(null)

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), 5000)
    return () => clearTimeout(timer)
  }, [notice])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && setDrawing(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const run = useCallback(async (...args: Parameters<typeof send>) => {
    try {
      await send(...args)
      return true
    } catch (error) {
      setNotice((error as Error).message)
      return false
    }
  }, [])
  const waiting = world?.sos.filter((s) => s.status === 'review').length ?? 0

  const finishDrawing = useCallback(
    (ring: LonLat[] | null) => {
      setDrawing(false)
      if (ring) run('POST', '/floods', { ring })
      else setNotice('Press and drag a loop around the flooded area.')
    },
    [run],
  )
  const clearFlood = useCallback((id: string) => run('DELETE', `/floods/${id}`), [run])

  return (
    <div className="app">
      <main className="map-area">
        <div className="map-frame">
          <ReliefMap
            world={world}
            onTick={onTick}
            drawing={drawing}
            onDrawn={finishDrawing}
            onClearFlood={clearFlood}
            focus={focus}
          />
          <div className="map-top">
            <div className="map-tools">
              <button
                className="button primary"
                aria-pressed={drawing}
                disabled={!world}
                onClick={() => setDrawing(!drawing)}
              >
                {drawing ? 'Cancel drawing' : 'Draw flood'}
              </button>
              <button
                className="button"
                disabled={!world || world.floods.some((f) => f.name === 'Adyar river')}
                onClick={() => run('POST', '/floods/adyar')}
              >
                Flood the Adyar
              </button>
              <button className="button" onClick={() => setComparing(true)}>
                Compare plans
              </button>
              {!inbox && (
                <button className="button" disabled={!world} onClick={() => setInbox(true)}>
                  SOS messages{waiting > 0 && ` (${waiting} to check)`}
                </button>
              )}
            </div>
            {world && (
              <WeatherCard weather={world.weather} onStorm={(on) => run('POST', '/storm', { on })} />
            )}
            <div role="status" className="notices">
              {drawing && <p className="notice">Press and drag a loop around the flooded area</p>}
              {notice && <p className="notice">{notice}</p>}
              {!connected && (
                <p className="notice">
                  {busy ? 'The demo is full right now. Trying again shortly.' : 'Connecting to the server…'}
                </p>
              )}
            </div>
          </div>
        </div>
        {inbox && world && <SosInbox world={world} run={run} onClose={() => setInbox(false)} />}
      </main>

      {comparing && <Comparison onClose={() => setComparing(false)} />}

      <aside className="panel">
        <header className="panel-head">
          <div>
            <h1>Chennai flood relief</h1>
            <p className="summary">{world ? summary(world) : 'Loading…'}</p>
          </div>
          <time className="clock">{world ? clockText(world.clock) : '--:--'}</time>
          {world && (
            <div className="controls">
              <button
                className="button small"
                onClick={() => run('POST', '/control', { paused: !world.paused })}
              >
                {world.paused ? 'Resume' : 'Pause'}
              </button>
              <div className="speeds" role="group" aria-label="Simulation speed">
                {SPEEDS.map((speed) => (
                  <button
                    key={speed}
                    aria-pressed={world.speed === speed}
                    onClick={() => run('POST', '/control', { speed })}
                  >
                    {speed}×
                  </button>
                ))}
              </div>
              <button className="button small quiet" onClick={() => run('POST', '/reset')}>
                Restart
              </button>
            </div>
          )}
        </header>

        {world && world.approvals.length > 0 && (
          <section className="decisions" aria-label="Decisions needed">
            {world.approvals.map((a) => (
              <article key={a.id} className="decision">
                <h2>{a.title}</h2>
                <p>{a.detail}</p>
                <div className="decision-actions">
                  <button
                    className="button primary"
                    onClick={() => run('POST', `/approvals/${a.id}`, { approved: true })}
                  >
                    {a.approve}
                  </button>
                  <button
                    className="button"
                    onClick={() => run('POST', `/approvals/${a.id}`, { approved: false })}
                  >
                    {a.decline}
                  </button>
                </div>
              </article>
            ))}
          </section>
        )}

        {world && <Deliveries world={world} onFocus={(at) => setFocus({ at })} />}

        <section className="feed">
          <h2>Agent activity</h2>
          <ol aria-live="polite">
            {world?.feed.map((m) => (
              <li key={m.id} className={m.kind}>
                <span className="who">{m.agent}</span>
                <time>{clockText(m.at)}</time>
                <p>{m.text}</p>
              </li>
            ))}
          </ol>
        </section>
      </aside>
    </div>
  )
}

function summary(world: World) {
  const moving = world.trucks.filter((t) => t.status === 'delivering').length
  return `${moving} on the way, ${world.delivered} delivered`
}

function Deliveries({ world, onFocus }: { world: World; onFocus: (at: LonLat) => void }) {
  const rows = world.orders
    .map((order) => {
      const truck = world.trucks.find((t) => t.id === order.truck)
      const shelter = world.shelters.find((s) => s.id === order.shelter)!
      let when = 'Needs a truck'
      let sort = 1e6
      let stuck = false
      if (order.status === 'by_boat') {
        sort = order.due! - world.clock
        when = `${Math.max(1, Math.ceil(sort))} min`
      } else if (truck && truck.status === 'delivering') {
        sort = truck.left
        when = `${Math.max(1, Math.ceil(truck.left))} min`
      } else if (truck) {
        sort = -1
        stuck = true
        when = 'Stuck'
      }
      return { order, truck, shelter, when, sort, stuck }
    })
    .sort((a, b) => a.sort - b.sort)

  return (
    <section className="deliveries">
      <h2>Deliveries</h2>
      {rows.length === 0 && <p className="empty">Every shelter has enough for now.</p>}
      <ul>
        {rows.map(({ order, truck, shelter, when, stuck }) => (
          <li key={order.id}>
            <button onClick={() => onFocus(truck ? truck.at : shelter.at)}>
              <span className={`tag ${stuck ? 'stuck' : truck ? '' : 'none'}`}>
                {truck?.id ?? (order.status === 'by_boat' ? 'Boat' : '–')}
              </span>
              <span className="what">
                <strong>
                  {order.sos && <b className="sos-chip">SOS</b>}
                  {shelter.name}
                </strong>
                {order.qty.toLocaleString('en-IN')} {world.units[order.item]} {ITEM[order.item]}
                {truck && truck.reroutes > 0 && ', rerouted'}
              </span>
              <span className={stuck ? 'when bad' : 'when'}>{when}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
