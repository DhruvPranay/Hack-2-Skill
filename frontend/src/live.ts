import { useEffect, useRef, useState } from 'react'

export type LonLat = [number, number]
export type Item = 'water' | 'food' | 'medicine'
export type TruckStatus = 'idle' | 'delivering' | 'returning' | 'waiting' | 'caught'

export interface Truck {
  id: string
  depot: string
  status: TruckStatus
  order: string | null
  at: LonLat
  left: number
  km: number
  reroutes: number
  path: LonLat[]
  abandoned: LonLat[]
}
export interface Place {
  id: string
  name: string
  at: LonLat
}
export interface Supplier extends Place {
  stock: Record<Item, number>
}
export interface Shelter extends Place {
  people: number
  cover: Record<Item, number>
}
export interface Order {
  id: string
  shelter: string
  item: Item
  qty: number
  status: 'open' | 'on_road' | 'by_boat'
  supplier: string | null
  truck: string | null
  due: number | null
  sos: string | null
}
export interface Sos {
  id: string
  text: string
  at: number
  status: 'reading' | 'review' | 'sending' | 'helped' | 'dismissed'
  reason: string
  summary: string
  language: string
  shelter: string | null
  people: number | null
  items: Item[]
  vulnerable: string[]
  urgency: 'critical' | 'high' | 'normal'
  rescue: boolean
}
export interface Flood {
  id: string
  name: string
  ring: LonLat[]
  roadsBlocked: number
}
export interface Risk {
  id: string
  name: string
  ring: LonLat[]
  rain: number
}
export interface Weather {
  storm: string | null
  at: string | null
  now: number | null
  total: number | null
  word: string | null
  problem: string | null
}
export interface Approval {
  id: string
  title: string
  detail: string
  approve: string
  decline: string
}
export interface FeedItem {
  id: string
  at: number
  agent: string
  kind: 'info' | 'action' | 'alert'
  text: string
  truck: string | null
}
export interface World {
  version: number
  clock: number
  speed: number
  paused: boolean
  bounds: [number, number, number, number]
  units: Record<Item, string>
  suppliers: Supplier[]
  shelters: Shelter[]
  trucks: Truck[]
  floods: Flood[]
  risks: Risk[]
  weather: Weather | null
  blocked: LonLat[][]
  orders: Order[]
  delivered: number
  approvals: Approval[]
  sos: Sos[]
  feed: FeedItem[]
}
export interface Tick {
  clock: number
  trucks: Record<string, { at: LonLat; left: number }>
}

/**
 * Keeps a live copy of the simulation. Full state goes through React; the
 * ten-per-second truck positions go straight to the map through `onTick`.
 */
export function useLive() {
  const [world, setWorld] = useState<World | null>(null)
  const [connected, setConnected] = useState(false)
  const onTick = useRef<(tick: Tick) => void>(() => {})

  useEffect(() => {
    let socket: WebSocket
    let retry: number
    let closed = false

    const connect = () => {
      const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${scheme}://${location.host}/ws`)
      socket.onopen = () => setConnected(true)
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data)
        if (message.type === 'state') setWorld(message)
        else onTick.current(message)
      }
      socket.onclose = () => {
        if (closed) return
        setConnected(false)
        retry = window.setTimeout(connect, 1000)
      }
    }
    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      socket.close()
    }
  }, [])

  return { world, connected, onTick }
}

export async function send(method: 'POST' | 'DELETE', path: string, body?: unknown) {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new Error("Can't reach the server. Check that it is running.")
  }
  if (!response.ok) {
    const detail = await response.json().then((d) => d.detail, () => null)
    throw new Error(typeof detail === 'string' ? detail : 'That did not work. Try again.')
  }
}

export const clockText = (minutes: number) => {
  const m = Math.floor(minutes)
  return `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}
