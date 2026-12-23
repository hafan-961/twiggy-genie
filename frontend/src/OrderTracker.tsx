// Follows one order live, until it is delivered or cancelled.
import { useEffect, useRef, useState } from 'react'
import type { Order } from './types.ts'

const STEPS = [
  ['PLACED', 'Placed'],
  ['ACCEPTED', 'Accepted'],
  ['PREPARING', 'Preparing'],
  ['OUT_FOR_DELIVERY', 'On the way'],
  ['DELIVERED', 'Delivered'],
]

export default function OrderTracker({ id }: { id: number }) {
  const [order, setOrder] = useState<Order | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const loaded = order !== null

  useEffect(() => {
    // The browser keeps this open, and reconnects by itself if the connection drops.
    const source = new EventSource(`/api/orders/${id}/events`)
    source.onmessage = (event) => {
      const latest: Order = JSON.parse(event.data)
      setOrder(latest)
      if (latest.status === 'DELIVERED' || latest.status === 'CANCELLED') source.close()
    }
    return () => source.close()
  }, [id])

  // It appears after the chat has already scrolled down, so bring it into view.
  useEffect(() => {
    if (loaded) box.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [loaded])

  if (!order) return null
  const cancelled = order.status === 'CANCELLED'
  const reached = STEPS.findIndex(([status]) => status === order.status)
  return (
    <div
      ref={box}
      className="mt-2 rounded-xl border border-stone-200 p-3 text-sm"
      aria-live="polite"
    >
      <p className="font-medium">
        Order #{order.order_id} from {order.restaurant_name}
      </p>
      {cancelled ? (
        <p className="mt-1 text-red-700">Cancelled</p>
      ) : (
        <>
          <ol className="mt-2 flex gap-1">
            {STEPS.map(([status, label], index) => (
              <li
                key={status}
                aria-current={index === reached ? 'step' : undefined}
                className={`flex-1 border-t-4 pt-1 text-xs ${
                  index <= reached ? 'border-orange-500' : 'border-stone-200 text-stone-400'
                } ${index === reached ? 'font-semibold' : ''}`}
              >
                {label}
              </li>
            ))}
          </ol>
          <p className="mt-2 text-xs text-stone-500">{order.status_note}</p>
        </>
      )}
    </div>
  )
}
