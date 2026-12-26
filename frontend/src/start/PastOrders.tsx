// Everything they ordered, as part of the profile, to order it once more.
import { useEffect, useState } from 'react'
import { api, problemOf } from '../api.ts'
import { Button, Notice } from '../parts.tsx'
import type { Order, Problem } from '../types.ts'
import { inWords, orderTitle, placesOf, rupees } from '../words.ts'

const FEW = 3 // to begin with

const day = (at: string) =>
  new Date(at).toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
    timeZone: 'Asia/Kolkata',
  })

export default function PastOrders({ onAgain }: { onAgain: (order: Order) => void }) {
  const [orders, setOrders] = useState<Order[] | null>(null) // null until they have loaded
  const [all, setAll] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  useEffect(() => {
    api<Order[]>('/orders').then(setOrders, (error) => setProblem(problemOf(error)))
  }, [])
  const shown = all ? orders : orders?.slice(0, FEW)

  return (
    <section aria-labelledby="past-orders">
      <h3 id="past-orders">Your orders</h3>
      {orders?.length === 0 && <p>None yet. What you order is listed here, to have it again.</p>}
      <ul className="past">
        {shown?.map((order) => (
          <li key={order.order_id}>
            <div>
              <b>{inWords(placesOf(order.items), 'and')}</b>
              <p>{order.items.map((item) => `${item.quantity} × ${item.name}`).join(', ')}</p>
              <small>
                {day(order.placed_at)}, {rupees(order.total)}, {orderTitle(order.status).toLowerCase()}
              </small>
            </div>
            <Button aria-label={`Order number ${order.order_id} again`} onClick={() => onAgain(order)}>
              Order again
            </Button>
          </li>
        ))}
      </ul>
      {!all && orders && orders.length > FEW && (
        <Button kind="quiet" className="out" onClick={() => setAll(true)}>
          Show {orders.length - FEW} more
        </Button>
      )}
      {problem && (
        <div role="alert">
          <Notice {...problem} />
        </div>
      )}
    </section>
  )
}
