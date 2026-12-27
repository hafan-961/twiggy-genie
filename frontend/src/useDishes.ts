// Every dish this person can have and order now, to browse and to compare. The server decides which
// ones those are.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, problemOf } from './api.ts'
import type { Dish, Problem } from './types.ts'
import { useNow } from './useNow.ts'

export type DishesControl = {
  dishes: Dish[] | null // null until they have loaded
  why: string | null // if there are none: "No restaurant in Pune is open right now. ..."
  problem: Problem | null
  reload: () => void
  /** What to send along to leave out the same dishes, and what else decides about them. */
  query: string
  rules: string
}

/** `rules`: what decides which dishes suit them. Another one gets a new list. */
export function useDishes(avoid: string[], rules: string): DishesControl {
  const [dishes, setDishes] = useState<Dish[] | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const latest = useRef(0)
  const query = new URLSearchParams(avoid.map((each) => ['exclude_allergens', each])).toString()

  const reload = useCallback(() => {
    const mine = ++latest.current
    api<Dish[]>(`/dishes?${query}`).then(
      (all) => {
        if (mine !== latest.current) return
        setDishes(all)
        setProblem(null)
      },
      (error) => {
        if (mine !== latest.current) return
        // An old list may hold what they just said they can't have.
        setDishes(null)
        setProblem(problemOf(error))
      },
    )
  }, [query])
  useEffect(reload, [reload, rules])

  // A restaurant that has closed since then takes its dishes along.
  const now = useNow()
  const open = dishes?.some(({ closes_at }) => closes_at !== null && Date.parse(closes_at) <= now)
    ? dishes.filter(({ closes_at }) => closes_at === null || Date.parse(closes_at) > now)
    : dishes

  // Without any, say why. The server knows, down to when the first restaurant opens.
  const none = open?.length === 0
  const [why, setWhy] = useState<string | null>(null)
  useEffect(() => {
    if (!none) return
    let stale = false
    const tell = (note: string | null) => stale || setWhy(note)
    api<{ note: string | null }>(`/restaurants?limit=1&${query}`).then(
      ({ note }) => tell(note),
      () => tell(null),
    )
    return () => {
      stale = true
    }
  }, [none, query, rules])

  return { dishes: open, why, problem, reload, query, rules }
}
