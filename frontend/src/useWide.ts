import { useSyncExternalStore } from 'react'

// The same width as in the CSS: below it the bill is a bar at the bottom.
const query = window.matchMedia('(min-width: 900px)')

export const useWide = () =>
  useSyncExternalStore(
    (changed) => {
      query.addEventListener('change', changed)
      return () => query.removeEventListener('change', changed)
    },
    () => query.matches,
  )
