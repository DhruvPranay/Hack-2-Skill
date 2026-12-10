import type { Sos, World } from '../live'

/** A small, calm city for tests to change. */
export const city = (changes: Partial<World> = {}): World => ({
  version: 1,
  clock: 372,
  speed: 1,
  paused: false,
  bounds: [80, 12.9, 80.4, 13.2],
  units: { water: 'L', food: 'packs', medicine: 'kits' },
  places: [
    { id: 'velachery-lake', name: 'Velachery lake' },
    { id: 'adyar', name: 'Adyar river' },
  ],
  suppliers: [],
  shelters: [
    { id: 'adyar', name: 'Adyar Community Hall', at: [80.25, 13], people: 420, cover: { water: 7, food: 2.5, medicine: 9 } },
  ],
  trucks: [
    { id: 'T1', depot: 'guindy', status: 'delivering', order: 'o1', at: [80.2, 13], left: 12.4, km: 6, reroutes: 1, path: [], abandoned: [] },
  ],
  floods: [],
  risks: [],
  weather: { storm: null, at: '15:00', now: 0, total: 0, word: 'dry', problem: null },
  blocked: [],
  orders: [
    { id: 'o1', shelter: 'adyar', item: 'food', qty: 263, status: 'on_road', supplier: 'guindy', truck: 'T1', due: null, sos: null },
  ],
  delivered: 3,
  approvals: [],
  sos: [],
  feed: [
    { id: 'm2', at: 371, agent: 'Coordinator', kind: 'action', text: 'T1 is on its way.', truck: 'T1' },
    { id: 'm1', at: 370, agent: 'Sentinel', kind: 'alert', text: 'Velachery lake is at risk.', truck: null },
  ],
  ...changes,
})

export const message = (changes: Partial<Sos> = {}): Sos => ({
  id: 's1', text: 'தண்ணி இல்ல', at: 370, status: 'review', reason: "It doesn't say how many people.",
  summary: 'People need water.', language: 'Tamil', shelter: 'adyar', people: null,
  items: ['water'], vulnerable: [], urgency: 'high', rescue: false, ...changes,
})
