// The order on its way: found again after a reload, and followed live.
import { useCallback, useEffect, useState } from 'react'
import { api } from './api.ts'
import type { Order } from './types.ts'

export const isOver = (order: Order) => ['DELIVERED', 'CANCELLED'].includes(order.status)

export type OrderControl = {
  id: number | null // known a moment before the order itself
  order: Order | null
  lost: boolean // not connected right now
  hasOrdered: boolean // ever, so that "my usual" makes sense
  usual: Order | null // what they order most
  follow: (id: number) => void
  /** Looks for an order that is on its way. */
  find: () => void
  /** Throws an ApiError if it is too late. */
  cancel: () => Promise<void>
  dismiss: () => void
}

export function useOrder(): OrderControl {
  // `asked` goes up when someone asks again, which opens a new stream and so gets the status now.
  const [followed, setFollowed] = useState<{ id: number; asked: number } | null>(null)
  const [order, setOrder] = useState<Order | null>(null)
  const [lost, setLost] = useState(false)
  const [hasOrdered, setHasOrdered] = useState(false)
  const [usual, setUsual] = useState<Order | null>(null)
  const id = followed?.id ?? null
  useEffect(() => {
    api<Order | null>('/orders/usual').then(setUsual, () => {})
  }, [id]) // and again when there is a new order

  const follow = useCallback((next: number) => {
    setHasOrdered(true)
    setFollowed((last) => ({ id: next, asked: (last?.asked ?? 0) + 1 }))
  }, [])

  const find = useCallback(() => {
    const show = (orders: Order[]) => {
      setHasOrdered((before) => before || orders.some((each) => each.status !== 'CANCELLED'))
      const running = orders.find((each) => !isOver(each))
      if (!running) return
      const next = { id: running.order_id, asked: 0 }
      setFollowed((last) => (last && last.id >= next.id ? last : next))
    }
    // If it fails, there is just no order to show. The cart says that we are not connected.
    api<Order[]>('/orders').then(show, () => {})
  }, [])

  useEffect(find, [find])

  useEffect(() => {
    if (!followed) return
    let source: EventSource
    let later = 0
    const open = () => {
      source = new EventSource(`/api/orders/${followed.id}/events`)
      source.onmessage = (event) => {
        const latest: Order = JSON.parse(event.data)
        setOrder(latest)
        setLost(false)
        if (isOver(latest)) source.close()
      }
      source.onerror = () => {
        setLost(true)
        // The browser tries again by itself, unless the server refused.
        if (source.readyState === EventSource.CLOSED) later = window.setTimeout(open, 5000)
      }
    }
    open()
    return () => {
      source.close()
      window.clearTimeout(later)
    }
  }, [followed])

  const cancel = useCallback(async () => {
    setOrder(await api<Order>(`/orders/${id}/cancel`, { method: 'POST' }))
  }, [id])

  const dismiss = useCallback(() => {
    setFollowed(null)
    setOrder(null)
    setLost(false)
  }, [])

  return {
    id,
    order: order?.order_id === id ? order : null,
    lost,
    hasOrdered,
    usual,
    follow,
    find,
    cancel,
    dismiss,
  }
}
