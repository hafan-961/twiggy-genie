// What to tap in an empty chat, so that nobody has to start from a blank page.
import type { Profile } from '../types.ts'

/** Each idea is sent the way it is written. */
export function ideas({ diet }: Profile, hasOrdered: boolean) {
  const all = [
    'Show restaurants',
    'Find vegetarian food',
    'Show food under ₹200',
    // The restaurants have no spicy Jain dish
    ...(diet === 'jain' ? [] : ['Find spicy dishes']),
  ]
  return hasOrdered ? ['Track my order', 'My usual', ...all] : all
}
