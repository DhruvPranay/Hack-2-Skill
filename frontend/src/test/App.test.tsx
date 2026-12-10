import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import axe from 'axe-core'
import { beforeEach, expect, test, vi } from 'vitest'
import { App } from '../App'
import type { World } from '../live'
import { city, message } from './world'

// The map needs a real graphics card. It is checked by hand in a browser.
vi.mock('../ReliefMap', () => ({ ReliefMap: () => null }))

/** Stands in for the server's live updates. */
class FakeSocket extends EventTarget {
  static latest: FakeSocket
  sent: string[] = []
  constructor(readonly url: string) {
    super()
    FakeSocket.latest = this
  }
  send(text: string) {
    this.sent.push(text)
  }
  close() {}
}

const show = (world: World) =>
  act(() => {
    const data = JSON.stringify({ type: 'state', ...world })
    FakeSocket.latest.dispatchEvent(new MessageEvent('message', { data }))
  })

let calls: [string, unknown][]
let reply: () => Response

beforeEach(() => {
  calls = []
  reply = () => new Response(null, { status: 204 })
  vi.stubGlobal('innerWidth', 1440) // wide enough to open the SOS inbox
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('fetch', async (url: string, options?: RequestInit) => {
    calls.push([url, options?.body ? JSON.parse(options.body as string) : undefined])
    return reply()
  })
  render(<App />)
})

const problems = async () => {
  // jsdom can't measure colours, so contrast is checked in a real browser.
  const result = await axe.run(document, { rules: { 'color-contrast': { enabled: false } } })
  return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(' ')}`)
}

test('names its room in the first message, not in the address', () => {
  act(() => void FakeSocket.latest.dispatchEvent(new Event('open')))
  expect(FakeSocket.latest.url).not.toContain('room')
  expect(JSON.parse(FakeSocket.latest.sent[0]).room).toMatch(/^[0-9a-f]{24}$/)
})

test('has no accessibility problems in its busiest state', async () => {
  show(city({
    approvals: [{ id: 'a1', title: 'Close the roads?', detail: 'Rain.', approve: 'Close roads', decline: 'Keep open' }],
    sos: [message(), message({ id: 's2', status: 'sending', people: 40 })],
  }))
  expect(await problems()).toEqual([])
})

test('announces alerts only, not every delivery', () => {
  show(city())
  const spoken = screen.getAllByRole('status').map((el) => el.textContent).join(' ')
  expect(spoken).toContain('Velachery lake is at risk.')
  expect(spoken).not.toContain('T1 is on its way.')
})

test('a place can be flooded with the keyboard alone', async () => {
  const user = userEvent.setup()
  show(city())
  await user.selectOptions(screen.getByLabelText('Place to flood'), 'Velachery lake')
  await user.tab()
  await user.keyboard('{Enter}')
  expect(calls).toEqual([['/api/floods/places/velachery-lake', undefined]])
})

test('flooded places leave the list', () => {
  show(city({ floods: [{ id: 'f1', name: 'Adyar river', ring: [], roadsBlocked: 19 }] }))
  const names = within(screen.getByLabelText('Place to flood')).getAllByRole('option').map((o) => o.textContent)
  expect(names).toEqual(['Velachery lake'])
})

test('focus moves on after the last decision', async () => {
  const user = userEvent.setup()
  show(city({
    approvals: [{ id: 'a1', title: 'Close the roads?', detail: 'Rain.', approve: 'Close roads', decline: 'Keep open' }],
  }))
  await user.click(screen.getByRole('button', { name: 'Keep open' }))
  expect(calls).toEqual([['/api/approvals/a1', { approved: false }]])
  expect(document.activeElement).toBe(screen.getByRole('heading', { level: 1 }))
})

test('an unclear SOS can be completed and sent', async () => {
  const user = userEvent.setup()
  show(city({ sos: [message()] }))
  await user.type(screen.getByLabelText('People'), '40')
  await user.click(screen.getByLabelText('Food'))
  await user.click(screen.getByRole('button', { name: 'Send help' }))
  expect(calls).toEqual([
    ['/api/sos/s1/send', { shelter: 'adyar', people: 40, items: ['water', 'food'], critical: false }],
  ])
})

test('messages are marked with their language', () => {
  show(city({ sos: [message()] }))
  expect(screen.getByText('தண்ணி இல்ல').getAttribute('lang')).toBe('ta')
})

test('a refused action explains itself', async () => {
  const user = userEvent.setup()
  reply = () => Response.json({ detail: 'Adyar river is already flooded.' }, { status: 409 })
  show(city())
  await user.click(screen.getByRole('button', { name: 'Flood it' }))
  expect(await screen.findByText('Adyar river is already flooded.')).toBeTruthy()
})

test('says so when the demo is full', () => {
  act(() => void FakeSocket.latest.dispatchEvent(new CloseEvent('close', { code: 1013 })))
  expect(screen.getByText(/demo is full/)).toBeTruthy()
})

test('the comparison shows all three plans, and closes', async () => {
  const user = userEvent.setup()
  const plan = { peopleOut: 0, wait: 44, strandedRuns: 1 }
  reply = () =>
    Response.json({
      storm: 'Cyclone Michaung', runs: 12, people: 3390,
      plans: { fixed: { ...plan, peopleOut: 880 }, own_way: plan, agents: plan },
    })
  show(city())
  await user.click(screen.getByRole('button', { name: 'Compare plans' }))
  expect(await screen.findByRole('cell', { name: '880' })).toBeTruthy()
  expect(await problems()).toEqual([])
  await user.click(screen.getByRole('button', { name: 'Close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
})

test('shelter supplies are available as a table', () => {
  show(city())
  expect(screen.getByText('1 running low')).toBeTruthy()
  expect(screen.getByRole('cell', { name: /2.5 h\s*low/, hidden: true })).toBeTruthy()
})
