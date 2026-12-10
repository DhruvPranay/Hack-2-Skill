import { useState } from 'react'
import type { Run, World } from './live'

interface Props {
  world: World | null
  run: Run
  drawing: boolean
  onDraw: (on: boolean) => void
  inbox: boolean
  onInbox: () => void
  onCompare: () => void
}

export function MapTools({ world, run, drawing, onDraw, inbox, onInbox, onCompare }: Props) {
  const waiting = world?.sos.filter((s) => s.status === 'review').length ?? 0
  return (
    <div className="map-tools">
      <button className="button primary" disabled={!world} onClick={() => onDraw(!drawing)}>
        {drawing ? 'Cancel drawing' : 'Draw flood'}
      </button>
      {world && <FloodPlace world={world} run={run} />}
      <button className="button" onClick={onCompare}>
        Compare plans
      </button>
      {!inbox && (
        <button className="button" disabled={!world} onClick={onInbox}>
          SOS messages{waiting > 0 && ` (${waiting} to check)`}
        </button>
      )}
    </div>
  )
}

/** Floods a known place, for anyone who can't draw one with a mouse or finger. */
function FloodPlace({ world, run }: { world: World; run: Run }) {
  const dry = world.places.filter((p) => !world.floods.some((f) => f.name === p.name))
  const [chosen, setChosen] = useState('adyar')
  const place = dry.find((p) => p.id === chosen) ?? dry[0]
  return (
    <form
      className="flood-place"
      onSubmit={(event) => {
        event.preventDefault()
        if (place) run('POST', `/floods/places/${place.id}`)
      }}
    >
      <label className="visually-hidden" htmlFor="flood-place">
        Place to flood
      </label>
      <select id="flood-place" value={place?.id ?? ''} onChange={(e) => setChosen(e.target.value)}>
        {dry.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
        {!place && <option value="">All flooded</option>}
      </select>
      <button className="button" disabled={!place}>
        Flood it
      </button>
    </form>
  )
}
