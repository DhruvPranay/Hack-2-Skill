import type { LonLat, Order, World } from './live'

const ITEM = { water: 'water', food: 'food', medicine: 'medicine' }
const LAST = 1e6

/** When an order should arrive, and where it belongs in the list. */
function arrival(order: Order, world: World) {
  const truck = world.trucks.find((t) => t.id === order.truck)
  const inMinutes = (minutes: number) => ({
    truck, stuck: false, sort: minutes, when: `${Math.max(1, Math.ceil(minutes))} min`,
  })
  if (order.status === 'by_boat') return inMinutes(order.due! - world.clock)
  if (truck?.status === 'delivering') return inMinutes(truck.left)
  if (truck) return { truck, stuck: true, sort: -1, when: 'Stuck' }
  return { truck, stuck: false, sort: LAST, when: 'Needs a truck' }
}

export function Deliveries({ world, onFocus }: { world: World; onFocus: (at: LonLat) => void }) {
  const rows = world.orders
    .map((order) => ({
      order,
      shelter: world.shelters.find((s) => s.id === order.shelter)!,
      ...arrival(order, world),
    }))
    .toSorted((a, b) => a.sort - b.sort)

  return (
    <section className="deliveries" aria-labelledby="deliveries-title">
      <h2 id="deliveries-title">Deliveries</h2>
      {rows.length === 0 && <p className="empty">Every shelter has enough for now.</p>}
      <ul>
        {rows.map(({ order, truck, shelter, when, stuck }) => (
          <li key={order.id}>
            <button title="Show on the map" onClick={() => onFocus(truck ? truck.at : shelter.at)}>
              <span className={`tag ${stuck ? 'stuck' : truck ? '' : 'none'}`}>
                {truck?.id ?? (order.status === 'by_boat' ? 'Boat' : '–')}
              </span>
              <span className="what">
                <strong>
                  {order.sos && <b className="sos-chip">SOS</b>}
                  {shelter.name}
                </strong>
                {order.qty.toLocaleString('en-IN')} {world.units[order.item]} {ITEM[order.item]}
                {truck && truck.reroutes > 0 && ', rerouted'}
              </span>
              <span className={stuck ? 'when bad' : 'when'}>{when}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
