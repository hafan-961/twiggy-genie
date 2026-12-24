// Which page is open, from the address: "#/dishes". So the browser's Back works, and links are links.
import { useSyncExternalStore } from 'react'

const read = () => location.hash.replace(/^#\/?/, '')
const listen = (changed: () => void) => {
  window.addEventListener('hashchange', changed)
  return () => window.removeEventListener('hashchange', changed)
}

export const link = {
  genie: '#/',
  dishes: '#/dishes',
  /** Who makes it. `by`: what matters most. */
  kind: (slug: string, by = '') => `#/dishes/${slug}${by && `/${by}`}`,
  dish: (id: string) => `#/dish/${id}`,
  restaurants: '#/restaurants',
  restaurant: (id: string) => `#/restaurants/${id}`,
}

/** The parts of the address. None: the chat with Genie. */
export const useRoute = () => useSyncExternalStore(listen, read).split('/').filter(Boolean)

/** Back to the chat, for an answer that is there. */
export const goToGenie = () => {
  if (read()) location.hash = link.genie
}
