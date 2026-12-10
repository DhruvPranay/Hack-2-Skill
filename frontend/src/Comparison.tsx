import { useEffect, useRef, useState } from 'react'

interface Plan {
  peopleOut: number
  wait: number
  strandedRuns: number
}
interface Result {
  storm: string
  runs: number
  people: number
  plans: Record<'fixed' | 'own_way' | 'agents', Plan>
}

const PLANS = [
  { id: 'fixed', name: 'Fixed routes', about: 'Set before the storm, never changed' },
  { id: 'own_way', name: 'Drivers find a way', about: 'They go round once water is reported' },
  { id: 'agents', name: 'Agents', about: 'They watch the rain and replan' },
] as const

export function Comparison({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    dialog.current?.showModal()
    fetch('/api/comparison')
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setResult, () => setFailed(true))
  }, [])

  const rows: [string, (plan: Plan) => string][] = result
    ? [
        [`People who ran out of supplies, of ${result.people.toLocaleString('en-IN')}`, (p) => String(p.peopleOut)],
        ['Time from order to delivery', (p) => `${p.wait} min`],
        ['Storms that stranded a truck', (p) => `${p.strandedRuns} of ${result.runs}`],
      ]
    : []

  return (
    <dialog ref={dialog} className="comparison" aria-labelledby="comparison-title" onClose={onClose}>
      <header>
        <h2 id="comparison-title">Do the agents help?</h2>
        <button className="button small quiet" onClick={() => dialog.current?.close()}>
          Close
        </button>
      </header>
      {failed && <p>The comparison could not be loaded. Close this and try again.</p>}
      {result && (
        <>
          <p>
            We ran the rain from {result.storm} {result.runs} times, starting at a different hour
            each time. Every plan had the same trucks, stock and floods.
          </p>
          <table>
            <thead>
              <tr>
                <th scope="col">
                  <span className="visually-hidden">Measure</span>
                </th>
                {PLANS.map((p) => (
                  <th key={p.id} scope="col" className={p.id}>
                    {p.name}
                    <small>{p.about}</small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(([label, value]) => (
                <tr key={label}>
                  <th scope="row">{label}</th>
                  {PLANS.map((p) => (
                    <td key={p.id} className={p.id} data-plan={p.name}>
                      {value(result.plans[p.id])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="fine">
            People and times are the middle result of the {result.runs} runs. These are simulations
            worked out ahead of time, so the map behind this doesn't affect them. No plan used boats.
          </p>
        </>
      )}
    </dialog>
  )
}
