import { useRef, useState, type FormEvent } from 'react'
import type { Item, Run, Sos, World } from './live'

const SAMPLES = [
  {
    label: 'Tamil',
    text: 'வேளச்சேரில 200 பேர் மாட்டிக்கிட்டோம். குடிக்க தண்ணி இல்ல. ரெண்டு பேருக்கு சர்க்கரை நோய், இன்சுலின் தீர்ந்துடுச்சு. சீக்கிரம் வாங்க!',
  },
  {
    label: 'Hinglish',
    text: 'Bhaiya Perambur mein paani bhar gaya hai, 60 log chhat pe hain, subah se kuch khaya nahi. Bachche bhi hain, please jaldi khana bhejo',
  },
  {
    label: 'English, no location',
    text: 'Need drinking water urgently, about 40 of us here, ground floor is flooded. Please help',
  },
]

const ITEMS: Item[] = ['water', 'food', 'medicine']
const URGENCY = { critical: 'Critical', high: 'High priority', normal: 'Normal priority' }

// So screen readers use the right voice for each message.
const LANG: Record<string, string> = {
  Tamil: 'ta', Hindi: 'hi', Telugu: 'te', English: 'en', Hinglish: 'hi-Latn', Tanglish: 'ta-Latn',
}

export function SosInbox({ world, run, onClose }: { world: World; run: Run; onClose: () => void }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    if (await run('POST', '/sos', { text })) setText('')
    setBusy(false)
  }

  return (
    <section className="sos" aria-labelledby="sos-title">
      <header>
        <h2 id="sos-title">SOS messages</h2>
        <button className="button small quiet" onClick={onClose}>
          Hide
        </button>
      </header>
      <form onSubmit={submit}>
        <label htmlFor="sos-text">Message, in any language</label>
        <textarea
          id="sos-text"
          rows={2}
          maxLength={1000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="sos-actions">
          <div className="samples">
            <span>Try</span>
            {SAMPLES.map((s) => (
              <button key={s.label} type="button" onClick={() => setText(s.text)}>
                {s.label}
              </button>
            ))}
          </div>
          <button className="button primary" disabled={busy || !text.trim()}>
            Send SOS
          </button>
        </div>
      </form>
      {world.sos.length > 0 && (
        <ul className="sos-list">
          {world.sos.map((sos) => (
            <Message key={sos.id} sos={sos} world={world} run={run} />
          ))}
        </ul>
      )}
    </section>
  )
}

function Message({ sos, world, run }: { sos: Sos; world: World; run: Run }) {
  const place = world.shelters.find((s) => s.id === sos.shelter)?.name
  const row = useRef<HTMLLIElement>(null)
  return (
    <li ref={row} className={sos.status} tabIndex={-1}>
      <p className="sos-text" lang={LANG[sos.language]}>{sos.text}</p>
      {sos.summary && <p className="sos-summary">{sos.summary}</p>}
      {sos.status === 'reading' && <p className="sos-state">Claude is reading this…</p>}
      {sos.status === 'sending' && (
        <p className="sos-state">
          <b className={sos.urgency}>{URGENCY[sos.urgency]}</b> Sending {sos.items.join(', ')} for{' '}
          {sos.people} near {place}
        </p>
      )}
      {sos.status === 'helped' && <p className="sos-state">Supplies delivered to {place}</p>}
      {sos.status === 'dismissed' && <p className="sos-state">Dismissed</p>}
      {sos.rescue && sos.status !== 'dismissed' && (
        <p className="sos-state">
          <b className="critical">Rescue needed</b> Call the rescue team
        </p>
      )}
      {sos.status === 'review' && (
        // The form is replaced once sent, so focus moves to the message itself.
        <Review sos={sos} world={world} run={run} onDone={() => row.current?.focus()} />
      )}
    </li>
  )
}

/** Starts with whatever Claude understood; the person fills in the rest. */
function Review({ sos, world, run, onDone }: { sos: Sos; world: World; run: Run; onDone: () => void }) {
  const [shelter, setShelter] = useState(sos.shelter ?? '')
  const [people, setPeople] = useState(sos.people?.toString() ?? '')
  const [items, setItems] = useState<Item[]>(sos.items)
  const [critical, setCritical] = useState(sos.urgency === 'critical')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const help = { shelter, people: Number(people), items, critical }
    if (await run('POST', `/sos/${sos.id}/send`, help)) onDone()
  }
  const dismiss = async () => {
    if (await run('POST', `/sos/${sos.id}/dismiss`)) onDone()
  }
  const toggle = (item: Item) =>
    setItems(items.includes(item) ? items.filter((i) => i !== item) : [...items, item])

  return (
    <form className="review-form" onSubmit={submit}>
      <p className="why">{sos.reason}</p>
      <label>
        Nearest shelter
        <select required value={shelter} onChange={(e) => setShelter(e.target.value)}>
          <option value="" disabled>
            Choose one
          </option>
          {world.shelters.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        People
        <input
          required
          type="number"
          min={1}
          max={20000}
          value={people}
          onChange={(e) => setPeople(e.target.value)}
        />
      </label>
      <fieldset>
        <legend>Send</legend>
        {ITEMS.map((item) => (
          <label key={item}>
            <input type="checkbox" checked={items.includes(item)} onChange={() => toggle(item)} />
            {item[0].toUpperCase() + item.slice(1)}
          </label>
        ))}
      </fieldset>
      <label className="check">
        <input type="checkbox" checked={critical} onChange={() => setCritical(!critical)} />
        Life at risk, send first
      </label>
      <div className="review-actions">
        <button className="button primary small" disabled={items.length === 0}>
          Send help
        </button>
        <button type="button" className="button small" onClick={dismiss}>
          Dismiss
        </button>
      </div>
    </form>
  )
}
