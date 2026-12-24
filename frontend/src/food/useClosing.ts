import type { Dish } from '../types.ts'
import { useNow } from '../useNow.ts'
import { timeLeft } from '../words.ts'

/** Whether the restaurant still takes orders. The server checks it too: this says so before you try. */
export function useClosing({ closes_at }: Dish) {
  const now = useNow()
  if (closes_at === null) return { shut: false, soon: '' }
  const left = Date.parse(closes_at) - now
  const soon = left > 0 && left <= 3_600_000 ? `Closes in ${timeLeft(closes_at, now)}` : ''
  return { shut: left <= 0, soon }
}
