// Looks again every 10 seconds, for what others change. Only while someone uses the page: each look
// keeps the database awake.
import { useEffect } from 'react'

const LOOK_MS = 10_000
const WATCHED_MS = 3 * 60_000

/** `paused`: not now, such as while Genie is answering, or once there is nothing left to see. */
export function useWatching(look: () => void, paused: boolean) {
  useEffect(() => {
    if (paused) return
    let touched = Date.now()
    const onTouch = () => (touched = Date.now())
    const events = ['pointermove', 'pointerdown', 'keydown', 'focus'] as const
    for (const name of events) window.addEventListener(name, onTouch, { passive: true })
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible' && Date.now() - touched < WATCHED_MS) look()
    }, LOOK_MS)
    return () => {
      clearInterval(timer)
      for (const name of events) window.removeEventListener(name, onTouch)
    }
  }, [look, paused])
}
