// The cart, as the server has it. Every rule is checked there: this only asks and shows.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, problemOf } from './api.ts'
import type { CartChange, CartView } from './types.ts'

export const NO_LIMIT = 1_000_000 // what the server stores after "no limit"

/** What the bill says itself needs no warning as well. */
function read(cart: CartView): CartView {
  const { max_total } = cart.limits
  return {
    ...cart,
    warnings: cart.warnings.filter((warning) => !warning.startsWith('Over your limit')),
    limits: {
      ...cart.limits,
      max_total: max_total && max_total < NO_LIMIT ? max_total : null,
      ignored: !!max_total && max_total >= NO_LIMIT, // the limit, for this order
    },
  }
}

/** The new number at once, before the server has answered. */
function guess(cart: CartView, { dish_id, quantity }: CartChange): CartView {
  const items = cart.items
    .map((item) =>
      item.dish_id === dish_id ? { ...item, quantity, line_total: item.price * quantity } : item,
    )
    .filter((item) => item.quantity > 0)
  return { ...cart, items, total: items.reduce((sum, item) => sum + item.line_total, 0) }
}

export type CartControl = {
  view: CartView | null // null until it has loaded
  problem: string
  reload: () => Promise<void>
  /** Throws an ApiError if the server refuses. */
  change: (change: CartChange) => Promise<void>
  /** Turns an ignored limit back on. The server takes out what went past it. Gives the new cart. */
  restoreLimit: () => Promise<CartView | void>
  /** A new chat: what the old one left out may show up again. */
  allowAgain: () => Promise<void>
}

export function useCart(): CartControl {
  const [view, setView] = useState<CartView | null>(null)
  const [problem, setProblem] = useState('')
  const queue = useRef<Promise<unknown>>(Promise.resolve()) // one call at a time, in order
  const latest = useRef(0) // only the last one's answer is shown

  const ask = useCallback((call: () => Promise<CartView>) => {
    const mine = ++latest.current
    const answer = queue.current.then(call).then((cart) => {
      if (mine !== latest.current) return
      setView(read(cart))
      setProblem('')
    })
    queue.current = answer.catch(() => {})
    return answer
  }, [])

  const reload = useCallback(
    () =>
      ask(() => api<CartView>('/cart')).catch((error) => {
        const { title, text } = problemOf(error)
        setProblem(`${title}. ${text}`)
      }),
    [ask],
  )

  const change = useCallback(
    async (body: CartChange) => {
      setView((cart) => cart && guess(cart, body))
      try {
        await ask(() =>
          api<CartView>('/cart/items', { method: 'POST', body: { ...body, mode: 'set' } }),
        )
      } catch (error) {
        reload() // the guess was wrong
        throw error
      }
    },
    [ask, reload],
  )

  const restoreLimit = useCallback(
    async () => {
      let after: CartView | undefined
      try {
        await ask(async () => (after = await api<CartView>('/cart/limit', { method: 'DELETE' })))
        return after
      } catch {
        await reload()
      }
    },
    [ask, reload],
  )
  const allowAgain = useCallback(
    () => ask(() => api<CartView>('/cart/allergens', { method: 'DELETE' })).catch(reload),
    [ask, reload],
  )

  useEffect(() => {
    reload()
  }, [reload])

  return { view, problem, reload, change, restoreLimit, allowAgain }
}
