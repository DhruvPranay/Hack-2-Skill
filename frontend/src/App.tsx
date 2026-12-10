import { useCallback, useEffect, useState } from 'react'
import { Comparison } from './Comparison'
import { Decisions } from './Decisions'
import { Deliveries } from './Deliveries'
import { clockText, send, useLive, type LonLat, type Run, type World } from './live'
import { MapTools } from './MapTools'
import { ReliefMap } from './ReliefMap'
import { Shelters } from './Shelters'
import { SosInbox } from './SosInbox'
import { WeatherCard } from './WeatherCard'

const SPEEDS = [1, 2, 4]
const NOTICE_SECONDS = 8

export function App() {
  const { world, connected, busy, onTickRef } = useLive()
  const [drawing, setDrawing] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [inbox, setInbox] = useState(() => window.innerWidth >= 1200 || window.innerWidth <= 820)
  const [comparing, setComparing] = useState(false)
  const [focus, setFocus] = useState<{ at: LonLat } | null>(null)

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), NOTICE_SECONDS * 1000)
    return () => clearTimeout(timer)
  }, [notice])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && setDrawing(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const run: Run = useCallback(async (...args) => {
    try {
      await send(...args)
      return true
    } catch (error) {
      setNotice((error as Error).message)
      return false
    }
  }, [])

  const finishDrawing = useCallback(
    (ring: LonLat[] | null) => {
      setDrawing(false)
      if (ring) run('POST', '/floods', { ring })
      else setNotice('Press and drag a loop around the flooded area.')
    },
    [run],
  )
  const clearFlood = useCallback((id: string) => run('DELETE', `/floods/${id}`), [run])
  const latestAlert = world?.feed.find((m) => m.kind === 'alert')?.text

  return (
    <>
      <a className="skip" href="#panel">
        Skip to decisions and deliveries
      </a>
      <main className="app">
        <section className="map-area" aria-label="Map and messages">
          <div className="map-frame">
            <ReliefMap
              world={world}
              onTickRef={onTickRef}
              drawing={drawing}
              onDrawn={finishDrawing}
              onClearFlood={clearFlood}
              focus={focus}
            />
            <div className="map-top">
              <MapTools
                world={world}
                run={run}
                drawing={drawing}
                onDraw={setDrawing}
                inbox={inbox}
                onInbox={() => setInbox(true)}
                onCompare={() => setComparing(true)}
              />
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
        </section>

        {comparing && <Comparison onClose={() => setComparing(false)} />}

        <section id="panel" className="panel" aria-labelledby="panel-title" tabIndex={-1}>
          <Header world={world} run={run} />
          {/* Screen readers hear alerts only; reading out every delivery would never stop. */}
          <p role="status" className="visually-hidden">
            {latestAlert}
          </p>
          {world && (
            <>
              <Decisions approvals={world.approvals} run={run} />
              <Deliveries world={world} onFocus={(at) => setFocus({ at })} />
              <Shelters shelters={world.shelters} />
            </>
          )}
          <Feed world={world} />
        </section>
      </main>
    </>
  )
}

function Header({ world, run }: { world: World | null; run: Run }) {
  const moving = world?.trucks.filter((t) => t.status === 'delivering').length
  return (
    <header className="panel-head">
      <div>
        <h1 id="panel-title" tabIndex={-1}>
          Chennai flood relief
        </h1>
        <p className="summary">
          {world ? `${moving} on the way, ${world.delivered} delivered` : 'Loading…'}
        </p>
      </div>
      <p className="clock">
        <span className="visually-hidden">Simulation time </span>
        {world ? clockText(world.clock) : '--:--'}
      </p>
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
  )
}

function Feed({ world }: { world: World | null }) {
  return (
    // Focusable so the list can be scrolled from the keyboard.
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <section className="feed" aria-labelledby="feed-title" tabIndex={0}>
      <h2 id="feed-title">Agent activity</h2>
      <ol>
        {world?.feed.map((m) => (
          <li key={m.id} className={m.kind}>
            <span className="who">{m.agent}</span>
            <time>{clockText(m.at)}</time>
            <p>{m.text}</p>
          </li>
        ))}
      </ol>
    </section>
  )
}
