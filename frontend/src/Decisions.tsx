import { useRef } from 'react'
import type { Approval, Run } from './live'

export function Decisions({ approvals, run }: { approvals: Approval[]; run: Run }) {
  const section = useRef<HTMLElement>(null)

  const decide = async (id: string, approved: boolean) => {
    const last = approvals.length === 1
    if (!(await run('POST', `/approvals/${id}`, { approved }))) return
    // The buttons are about to vanish. Move focus somewhere sensible, not to the top of the page.
    const next = last ? document.getElementById('panel-title') : section.current
    next?.focus()
  }

  if (approvals.length === 0) return null
  return (
    <section ref={section} className="decisions" aria-label="Decisions needed" tabIndex={-1}>
      {approvals.map((a) => (
        <article key={a.id} className="decision" aria-labelledby={`decision-${a.id}`}>
          <h2 id={`decision-${a.id}`}>{a.title}</h2>
          <p>{a.detail}</p>
          <div className="decision-actions">
            <button className="button primary" onClick={() => decide(a.id, true)}>
              {a.approve}
            </button>
            <button className="button" onClick={() => decide(a.id, false)}>
              {a.decline}
            </button>
          </div>
        </article>
      ))}
    </section>
  )
}
