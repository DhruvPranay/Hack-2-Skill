import type { Item, Shelter } from './live'

const ITEMS: [Item, string][] = [
  ['water', 'Water'],
  ['food', 'Food'],
  ['medicine', 'Medicine'],
]
const LOW_HOURS = 3

/** The same facts the map shows, as a table anyone can read. */
export function Shelters({ shelters }: { shelters: Shelter[] }) {
  const low = shelters.filter((s) => Math.min(...Object.values(s.cover)) < LOW_HOURS).length
  return (
    <details className="shelters">
      <summary>
        Shelter supplies
        <span>{low > 0 ? `${low} running low` : 'All above 3 hours'}</span>
      </summary>
      <table>
        <caption className="visually-hidden">Hours of supplies left at each shelter</caption>
        <thead>
          <tr>
            <th scope="col">Shelter</th>
            {ITEMS.map(([item, name]) => (
              <th key={item} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shelters.map((s) => (
            <tr key={s.id}>
              <th scope="row">
                {s.name}
                <small>{s.people} people</small>
              </th>
              {ITEMS.map(([item]) => (
                <td key={item} className={s.cover[item] < LOW_HOURS ? 'low' : undefined}>
                  {s.cover[item].toFixed(1)} h{s.cover[item] < LOW_HOURS && <small>low</small>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  )
}
