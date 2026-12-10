import { useEffect, useRef, useState, type RefObject } from 'react'
import {
  Map as MapGL,
  Marker,
  setWorkerUrl,
  type GeoJSONSource,
  type LngLatBoundsLike,
  type StyleSpecification,
} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import type { Feature, FeatureCollection } from 'geojson'
import type { Item, LonLat, Shelter, Tick, TruckStatus, World } from './live'

// The bundler moves files around, so MapLibre must be told where its worker is.
setWorkerUrl(workerUrl)

const INK = '#15324a'
const FLOOD = '#1667c7'
const DANGER = '#c8321f'
const RISK = '#c46a00'
const OLD_ROUTE_SECONDS = 12
const STATUS_TEXT: Record<TruckStatus, string> = {
  idle: 'at its depot',
  delivering: 'delivering',
  returning: 'heading back',
  waiting: 'stopped, no dry road ahead',
  caught: 'stuck in a flood',
}

const VIEW: LngLatBoundsLike = [80.15, 12.935, 80.305, 13.122]
const LIMITS: LngLatBoundsLike = [80.0, 12.895, 80.47, 13.165]

const collection = (features: Feature[]): FeatureCollection => ({
  type: 'FeatureCollection',
  features,
})
const line = (coordinates: LonLat[]): Feature => ({
  type: 'Feature',
  properties: {},
  geometry: { type: 'LineString', coordinates },
})
const polygon = (ring: LonLat[]): Feature => ({
  type: 'Feature',
  properties: {},
  geometry: { type: 'Polygon', coordinates: [[...ring, ring[0]]] },
})

const empty = () => ({ type: 'geojson' as const, data: collection([]) })
const round = { 'line-cap': 'round' as const, 'line-join': 'round' as const }

// Drawn from our own data file, so the map works without internet.
const STYLE: StyleSpecification = {
  version: 8,
  sources: {
    base: { type: 'geojson', data: '/api/basemap', attribution: '© OpenStreetMap contributors, weather by Open-Meteo.com' },
    // Open sea beyond the downloaded area, so wide screens have no hard edge.
    bay: {
      type: 'geojson',
      data: polygon([[80.329, 12.8], [80.8, 12.8], [80.8, 13.3], [80.329, 13.3]]),
    },
    risks: empty(),
    floods: empty(),
    blocked: empty(),
    old: empty(),
    routes: empty(),
    sketch: empty(),
  },
  layers: [
    { id: 'land', type: 'background', paint: { 'background-color': '#eef0ea' } },
    { id: 'bay', type: 'fill', source: 'bay', paint: { 'fill-color': '#d2e0e6', 'fill-antialias': false } },
    { id: 'sea', type: 'fill', source: 'base', filter: ['==', ['get', 'layer'], 'sea'], paint: { 'fill-color': '#d2e0e6', 'fill-antialias': false } },
    { id: 'river', type: 'line', source: 'base', filter: ['==', ['get', 'layer'], 'river'], layout: round, paint: { 'line-color': '#b9d2de', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 3, 14, 12] } },
    {
      id: 'minor', type: 'line', source: 'base', layout: round,
      filter: ['all', ['==', ['get', 'layer'], 'road'], ['in', ['get', 'kind'], ['literal', ['tertiary', 'secondary']]]],
      paint: { 'line-color': '#cdd2cc', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.5, 14, 3] },
    },
    {
      id: 'major', type: 'line', source: 'base', layout: round,
      filter: ['all', ['==', ['get', 'layer'], 'road'], ['in', ['get', 'kind'], ['literal', ['primary', 'trunk', 'motorway']]]],
      paint: { 'line-color': '#aeb7b1', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 1, 14, 5] },
    },
    { id: 'risk-fill', type: 'fill', source: 'risks', paint: { 'fill-color': RISK, 'fill-opacity': 0.16 } },
    { id: 'risk-edge', type: 'line', source: 'risks', paint: { 'line-color': RISK, 'line-width': 2, 'line-dasharray': [2, 2] } },
    { id: 'flood-fill', type: 'fill', source: 'floods', paint: { 'fill-color': FLOOD, 'fill-opacity': 0.3 } },
    { id: 'flood-edge', type: 'line', source: 'floods', paint: { 'line-color': FLOOD, 'line-width': 2 } },
    { id: 'blocked', type: 'line', source: 'blocked', layout: round, paint: { 'line-color': DANGER, 'line-width': 2 } },
    { id: 'old', type: 'line', source: 'old', paint: { 'line-color': DANGER, 'line-width': 3, 'line-dasharray': [2, 1.5], 'line-opacity': 0.75 } },
    { id: 'route-case', type: 'line', source: 'routes', layout: round, paint: { 'line-color': '#fff', 'line-width': 7 } },
    { id: 'route', type: 'line', source: 'routes', layout: round, paint: { 'line-color': INK, 'line-width': 4 } },
    { id: 'sketch', type: 'line', source: 'sketch', layout: round, paint: { 'line-color': FLOOD, 'line-width': 3 } },
  ],
}

/** Built without HTML strings, so no text can ever turn into markup. */
function element(tag: string, className = '', ...children: HTMLElement[]) {
  const el = document.createElement(tag)
  el.className = className
  el.append(...children)
  return el
}

function lowest(shelter: Shelter): [Item, number] {
  return (Object.entries(shelter.cover) as [Item, number][]).reduce((a, b) => (b[1] < a[1] ? b : a))
}

interface Props {
  world: World | null
  onTickRef: RefObject<(tick: Tick) => void>
  drawing: boolean
  onDrawn: (ring: LonLat[] | null) => void
  onClearFlood: (id: string) => void
  focus: { at: LonLat } | null
}

export function ReliefMap({ world, onTickRef, drawing, onDrawn, onClearFlood, focus }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapGL | null>(null)
  const markers = useRef(new Map<string, Marker>())
  const oldSeen = useRef(new Map<string, { key: string; since: number }>())
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const map = new MapGL({
      container: box.current!,
      style: STYLE,
      bounds: VIEW,
      // On wide screens, keep the city clear of the SOS inbox on the left.
      fitBoundsOptions: {
        padding: { top: 60, bottom: 30, left: window.innerWidth >= 1200 ? 350 : 30, right: 60 },
      },
      maxBounds: LIMITS,
      dragRotate: false,
      pitchWithRotate: false,
      attributionControl: { compact: false },
    })
    map.touchZoomRotate.disableRotation()
    map.keyboard.disableRotation()
    map.on('load', () => setReady(true))
    mapRef.current = map
    const known = markers.current
    return () => {
      known.clear()
      setReady(false)
      map.remove()
    }
  }, [])

  // Full state: shapes and labels.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready || !world) return
    const set = (id: string, features: Feature[]) =>
      (map.getSource(id) as GeoJSONSource).setData(collection(features))

    set('floods', world.floods.map((f) => polygon(f.ring)))
    set('risks', world.risks.map((r) => polygon(r.ring)))
    set('blocked', world.blocked.map(line))
    set('routes', world.trucks.filter((t) => t.order && t.path.length > 1).map((t) => line(t.path)))

    // Show a dropped route briefly, then let it go.
    const now = Date.now()
    set(
      'old',
      world.trucks
        .filter((t) => {
          if (t.abandoned.length < 2) {
            oldSeen.current.delete(t.id)
            return false
          }
          const key = `${t.reroutes}:${t.abandoned[0]}`
          const seen = oldSeen.current.get(t.id)
          if (seen?.key !== key) {
            oldSeen.current.set(t.id, { key, since: now })
            return true
          }
          return now - seen.since < OLD_ROUTE_SECONDS * 1000
        })
        .map((t) => line(t.abandoned)),
    )

    const keep = new Set<string>()
    const marker = (id: string, at: LonLat, make: () => Marker) => {
      keep.add(id)
      let m = markers.current.get(id)
      if (!m) {
        m = make().setLngLat(at).addTo(map)
        markers.current.set(id, m)
      } else {
        m.setLngLat(at)
      }
      return m.getElement()
    }

    for (const s of world.suppliers) {
      const el = marker(`supplier:${s.id}`, s.at, () =>
        new Marker({ element: element('div', 'place supplier', element('i'), element('span')), anchor: 'left', offset: [-7, 0] }),
      )
      el.querySelector('span')!.textContent = s.name
    }
    for (const s of world.shelters) {
      const el = marker(`shelter:${s.id}`, s.at, () =>
        new Marker({ element: element('div', 'place shelter', element('i'), element('span', '', element('b'), element('em'))), anchor: 'left', offset: [-7, 0] }),
      )
      const [item, hours] = lowest(s)
      const sos = world.sos.some((m) => m.shelter === s.id && m.status === 'sending')
      el.querySelector('b')!.textContent = s.name
      el.classList.toggle('calling', sos)
      el.querySelector('em')!.textContent = hours < 0.1 ? `Out of ${item}` : `${hours.toFixed(1)} h of ${item}`
      el.classList.toggle('urgent', hours < 3)
    }
    for (const t of world.trucks) {
      const el = marker(`truck:${t.id}`, t.at, () => new Marker({ element: element('div', 'truck') }))
      el.textContent = t.id
      el.setAttribute('role', 'img')
      el.setAttribute('aria-label', `Truck ${t.id}, ${STATUS_TEXT[t.status]}`)
      // Keep MapLibre's own classes; swap only ours.
      for (const s of Object.keys(STATUS_TEXT)) {
        el.classList.toggle(s, s === t.status)
      }
    }
    for (const f of world.floods) {
      const top = f.ring.reduce((a, b) => (b[1] > a[1] ? b : a))
      marker(`flood:${f.id}`, top, () => {
        const name = element('span')
        const button = element('button')
        const el = element('div', 'flood-label', name, button)
        name.textContent = f.name
        button.textContent = 'Clear'
        button.setAttribute('type', 'button')
        button.setAttribute('aria-label', `Clear ${f.name}`)
        button.addEventListener('click', () => onClearFlood(f.id))
        return new Marker({ element: el, anchor: 'bottom', offset: [0, -4] })
      })
    }
    for (const r of world.risks) {
      const top = r.ring.reduce((a, b) => (b[1] > a[1] ? b : a))
      marker(`risk:${r.id}`, top, () =>
        new Marker({ element: element('div', 'risk-label'), anchor: 'bottom', offset: [0, -4] }),
      ).textContent = `At risk: ${r.name}`
    }
    for (const [id, m] of markers.current) {
      if (!keep.has(id)) {
        m.remove()
        markers.current.delete(id)
      }
    }
  }, [world, ready, onClearFlood])

  // Ten times a second: move the trucks without re-rendering React.
  useEffect(() => {
    onTickRef.current = (tick) => {
      for (const [id, t] of Object.entries(tick.trucks)) {
        markers.current.get(`truck:${id}`)?.setLngLat(t.at)
      }
    }
  }, [onTickRef])

  useEffect(() => {
    if (focus) mapRef.current?.easeTo({ center: focus.at, zoom: 13.2 })
  }, [focus])

  // Freehand flood drawing, by mouse, pen or finger.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready || !drawing) return
    const container = map.getContainer()
    const surface = map.getCanvasContainer()
    const sketch = map.getSource('sketch') as GeoJSONSource
    let ring: LonLat[] = []
    let last: [number, number] | null = null

    const point = (event: PointerEvent): [number, number] => {
      const rect = surface.getBoundingClientRect()
      return [event.clientX - rect.left, event.clientY - rect.top]
    }
    const add = (p: [number, number]) => {
      const { lng, lat } = map.unproject(p)
      ring.push([lng, lat])
      last = p
    }
    const down = (event: PointerEvent) => {
      if (event.button !== 0 || last) return
      surface.setPointerCapture(event.pointerId)
      ring = []
      add(point(event))
    }
    const move = (event: PointerEvent) => {
      if (!last) return
      const p = point(event)
      if (Math.hypot(p[0] - last[0], p[1] - last[1]) < 4) return
      add(p)
      sketch.setData(collection([line(ring)]))
    }
    const up = () => {
      if (!last) return
      last = null
      onDrawn(ring.length >= 6 ? ring.slice(0, 1000) : null)
    }

    map.dragPan.disable()
    map.touchZoomRotate.disable()
    container.classList.add('drawing')
    surface.addEventListener('pointerdown', down)
    surface.addEventListener('pointermove', move)
    surface.addEventListener('pointerup', up)
    surface.addEventListener('pointercancel', up)
    return () => {
      surface.removeEventListener('pointerdown', down)
      surface.removeEventListener('pointermove', move)
      surface.removeEventListener('pointerup', up)
      surface.removeEventListener('pointercancel', up)
      container.classList.remove('drawing')
      if (mapRef.current !== map || !map.getSource('sketch')) return
      map.dragPan.enable()
      map.touchZoomRotate.enable()
      map.touchZoomRotate.disableRotation()
      sketch.setData(collection([]))
    }
  }, [drawing, ready, onDrawn])

  return <div ref={box} className="map" />
}
