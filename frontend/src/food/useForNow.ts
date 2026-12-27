// What suits the time of day and the weather. The server decides (app/core/moment.py).
import { useEffect, useState } from 'react'
import { api } from '../api.ts'
import type { ForNow } from '../types.ts'

const PATIENCE_MS = 2000 // the other dishes don't wait any longer for it

/** undefined while we ask, null if there is nothing to say. `query` and `rules`: as in useDishes. */
export function useForNow(query: string, rules: string) {
  const [now, setNow] = useState<ForNow | null>()

  useEffect(() => {
    let stale = false
    let over = 0
    let old = false // "Good for breakfast" isn't true at noon
    function ask() {
      const patience = setTimeout(() => stale || setNow((had) => had ?? null), PATIENCE_MS)
      const tell = (found: ForNow | null) => {
        clearTimeout(patience)
        if (stale) return
        setNow(found)
        old = false
        clearTimeout(over)
        if (!found?.until) return
        over = window.setTimeout(() => {
          old = true
          setNow(null)
        }, Date.parse(found.until) - Date.now())
      }
      api<ForNow>(`/moment?${query}`).then(tell, () => tell(null))
    }
    // Only when they are back: each question wakes the database.
    const look = () => document.visibilityState === 'visible' && old && ask()
    ask()
    document.addEventListener('visibilitychange', look)
    return () => {
      stale = true
      clearTimeout(over)
      document.removeEventListener('visibilitychange', look)
    }
  }, [query, rules])

  return now
}
