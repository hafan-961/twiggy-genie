// What to tap in an empty chat, so that nobody has to start from a blank page.
import type { Order, Profile } from '../types.ts'
import { placesOf } from '../words.ts'

/** Each idea is sent the way it is written. */
export function ideas({ diet }: Profile, hasOrdered: boolean, usual: Order | null) {
  const vegetarian = diet === 'veg' || diet === 'jain' // then "veg" goes without saying
  const [place, another] = usual ? placesOf(usual.items) : []
  const mine = place && !another ? `My usual from ${place}` : 'My usual'
  return [
    ...(hasOrdered ? [mine, 'Track my order'] : []),
    'Pick one for me',
    // The restaurants have no spicy Jain dish
    ...(diet === 'jain' ? [] : ['Something spicy']),
    vegetarian ? 'Food under ₹150' : 'Veg under ₹150',
  ]
}
