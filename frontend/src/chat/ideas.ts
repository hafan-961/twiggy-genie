// What to tap in an empty chat, so that nobody has to start from a blank page.
import type { Profile } from '../types.ts'

/** Each idea is sent the way it is written. */
export function ideas({ diet }: Profile, hasOrdered: boolean) {
  const vegetarian = diet === 'veg' || diet === 'jain' // then "veg" goes without saying
  return [
    ...(hasOrdered ? ['My usual', 'Track my order'] : []),
    'Pick one for me',
    // The restaurants have no spicy Jain dish
    ...(diet === 'jain' ? [] : ['Something spicy']),
    vegetarian ? 'Food under ₹150' : 'Veg under ₹150',
  ]
}
