// A friend's side of a group order. They have no login: a secret from when they joined says who
// they are. Every rule is checked on the server.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, problemOf } from '../api.ts'
import type { Dish, Problem } from '../types.ts'
import { useWatching } from '../useWatching.ts'
import type { GroupDish, GuestView } from './types.ts'

/** Nothing more can be done with this link. */
export const isOver = (error: unknown) =>
  error instanceof ApiError && ['GROUP_ENDED', 'GROUP_PLACED'].includes(error.code)

export type GuestControl = {
  view: GuestView | null // null until it has loaded
  dishes: Dish[] | null
  /** Why there is nothing to show. */
  problem: Problem | null
  /** The group is over: "The order has been placed, ..." */
  over: { placed: boolean } | null
  reload: () => void
  /** How many of a dish they want, 0 for none. Throws an ApiError if the server refuses. */
  set: (dishId: string, quantity: number) => Promise<void>
  /** Tells the host that they have chosen, or not yet after all. */
  sayDone: (done: boolean) => Promise<void>
}

export function useGuest(secret: string): GuestControl {
  const [view, setView] = useState<GuestView | null>(null)
  const [dishes, setDishes] = useState<Dish[] | null>(null)
  const [noCart, setNoCart] = useState<Problem | null>(null)
  const [noDishes, setNoDishes] = useState<Problem | null>(null)
  const [over, setOver] = useState<GuestControl['over']>(null)
  const queue = useRef<Promise<unknown>>(Promise.resolve()) // one call at a time, in order
  const latest = useRef(0) // only the last one's answer is shown

  const call = useCallback(
    async <T,>(path: string, method = 'GET', body?: unknown) => {
      try {
        return await api<T>(path, { method, body, headers: { 'X-Group-Guest': secret } })
      } catch (error) {
        if (isOver(error)) setOver({ placed: (error as ApiError).code === 'GROUP_PLACED' })
        throw error
      }
    },
    [secret],
  )
  const ask = useCallback((next: () => Promise<GuestView>) => {
    const mine = ++latest.current
    const answer = queue.current.then(next).then((cart) => {
      if (mine === latest.current) setView(cart)
      setNoCart(null)
    })
    queue.current = answer.catch(() => {})
    return answer
  }, [])

  const look = useCallback(() => {
    ask(() => call<GuestView>('/join/cart')).catch((error) => setNoCart(problemOf(error)))
  }, [ask, call])
  const loadDishes = useCallback(() => {
    call<GroupDish[]>('/join/dishes').then(
      (all) => {
        setDishes(all.map((dish) => ({ ...dish, eta_minutes: null, distance_km: 0 })))
        setNoDishes(null)
      },
      (error) => setNoDishes(problemOf(error)),
    )
  }, [call])
  const reload = useCallback(() => {
    look()
    loadDishes()
  }, [look, loadDishes])
  useEffect(() => {
    reload()
  }, [reload])

  useWatching(look, over !== null)
  const isPast = over !== null
  useEffect(() => {
    if (isPast) return
    const onShow = () => document.visibilityState === 'visible' && look()
    document.addEventListener('visibilitychange', onShow)
    return () => document.removeEventListener('visibilitychange', onShow)
  }, [look, isPast])

  async function set(dish_id: string, quantity: number) {
    try {
      await ask(() => call<GuestView>('/join/items', 'PUT', { dish_id, quantity }))
    } catch (error) {
      // The host's food rules changed since, or a restaurant closed.
      const code = error instanceof ApiError ? error.code : ''
      if (code === 'NOT_FOR_GROUP' || code === 'RESTAURANT_CLOSED') loadDishes()
      if (!isOver(error)) look() // what was added just before this may not have been shown
      throw error
    }
  }
  const sayDone = (done: boolean) => ask(() => call<GuestView>('/join/done', 'PUT', { done }))
  // One failed look is no reason to take away what is there.
  const problem = (!view && noCart) || (!dishes && noDishes) || null
  return { view, dishes, problem, over, reload, set, sayDone }
}
