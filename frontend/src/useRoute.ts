// Which page is open, from the address: "#/dishes". So the browser's Back works, and links are links.
import { useSyncExternalStore } from 'react'

const read = () => location.hash.replace(/^#\/?/, '')
const listen = (changed: () => void) => {
  window.addEventListener('hashchange', changed)
  return () => window.removeEventListener('hashchange', changed)
}

export const link = {
  genie: '#/',
  /** The start screen, also when something has been said. The chat is kept. */
  home: '#/home',
  dishes: '#/dishes',
  /** Who makes it. `by`: what matters most. */
  kind: (slug: string, by = '') => `#/dishes/${slug}${by && `/${by}`}`,
  dish: (id: string) => `#/dish/${id}`,
  restaurants: '#/restaurants',
  restaurant: (id: string) => `#/restaurants/${id}`,
}

/** The parts of the address. None: the chat with Genie. */
export const useRoute = () => useSyncExternalStore(listen, read).split('/').filter(Boolean)

let moved = false // from one of our pages to another
window.addEventListener('hashchange', () => {
  moved = true
})

/** Closes a page: back to where you were, or to the start if you came here from outside. */
export const close = () => {
  if (moved) history.back()
  else location.hash = link.genie
}

/** Back to the chat, for an answer that is there. */
export const goToGenie = () => {
  if (read()) location.hash = link.genie
}
