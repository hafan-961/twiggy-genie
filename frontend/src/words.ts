// How things are said on screen.
import { HINDI } from './hindi.ts'
import { ALLERGENS } from './options.ts'
import type { Language, Status, VegType } from './types.ts'

export const rupees = (amount: number) => `₹${amount.toLocaleString('en-IN')}`

/** "soy, peanut or egg" */
export function inWords(words: string[], last = 'or') {
  if (words.length < 2) return words.join('')
  return `${words.slice(0, -1).join(', ')} ${last} ${words[words.length - 1]}`
}

/** What Genie calls them: "Asha" for "Asha Rao", and for "K. Asha" too. As in app/core/names.py. */
export function firstName(name: string) {
  const words = name.trim().split(/\s+/)
  return words.find((word) => [...word.replace(/^\.+|\.+$/g, '')].length > 1) ?? name.trim()
}

export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** "tree nuts". Someone may also have said an allergy we have no label for. */
export function allergenName(id: string) {
  const known = ALLERGENS.find(([allergen]) => allergen === id)
  return (known ? known[1] : id.replaceAll('_', ' ')).toLowerCase()
}

// What restaurants put on their labels. For anything else, such as fish, Genie can only leave out
// dishes by their name, so nothing on screen may say that a dish is free of it.
// The words are the ones someone may use in the chat (ALLERGEN_TAGS in app/core/allergens.py).
const LABELLED =
  'dairy milk lactose gluten wheat soy soya peanut groundnut tree_nut cashew almond walnut pistachio nut egg shellfish prawn shrimp crab'
export const isLabelled = (allergen: string) => LABELLED.split(' ').includes(allergen)

/** "1 dish", "3 dishes" */
export const count = (number: number, one: string, more: string) =>
  `${number} ${number === 1 ? one : more}`

type From = { restaurant_name: string }

/** The restaurants of an order, each once. */
export const placesOf = (items: From[]) => [...new Set(items.map((item) => item.restaurant_name))]

/** "From Chaat Hub 1". If there are more, each dish says which one it is from. */
export function fromWhere(items: From[]) {
  const places = placesOf(items)
  return `From ${places.length > 1 ? `${places.length} restaurants` : places[0]}`
}

/** "Butter Chicken (Special)": the dish, and which one of it. A "Veg Thali (Coastal)" is a dish of
 * its own. */
export function dishName(name: string): { dish: string; size: string } {
  const match = name.match(/^(.+) \((Combo|Large|Regular|Special)\)$/)
  return match ? { dish: match[1], size: match[2] } : { dish: name, size: '' }
}

/** "Veg Thali (Coastal)" is "veg-thali-coastal" in an address, and its photo is at
 * /dishes/veg-thali-coastal.webp */
export const slug = (dish: string) =>
  dish
    .toLowerCase()
    .replace(/[^a-z]+/g, '-')
    .replace(/^-|-$/g, '')

export const VEG_WORDS: Record<VegType, string> = { veg: 'Veg', egg: 'Egg', nonveg: 'Non-veg' }

/** The steps of an order. `title` heads the bill while it is at that step. */
export const STEPS: { status: Status; name: string; title: string }[] = [
  { status: 'PLACED', name: 'Placed', title: 'Order placed' },
  { status: 'ACCEPTED', name: 'Accepted', title: 'Order accepted' },
  { status: 'PREPARING', name: 'Cooking', title: 'Being cooked' },
  { status: 'OUT_FOR_DELIVERY', name: 'On the way', title: 'On the way' },
  { status: 'DELIVERED', name: 'Delivered', title: 'Delivered' },
]
export const orderTitle = (status: Status) =>
  STEPS.find((step) => step.status === status)?.title ?? 'Cancelled'

/** A new step, as the chat tells it. `restaurant`: or restaurants, "Chaat Hub 1 and Spice Point 50". */
export function news(status: Status, restaurant: string, id: number, language?: Language) {
  if (language) return HINDI[language].news(status, restaurant, id)
  return {
    PLACED: `Order ${id} is placed.`,
    ACCEPTED: `${restaurant} accepted your order.`,
    PREPARING: 'Your food is being cooked.',
    OUT_FOR_DELIVERY: "It's on the way.",
    DELIVERED: 'Delivered. Enjoy your meal!',
    CANCELLED: `Order ${id} is cancelled. Nothing will arrive.`,
  }[status]
}

/** "7:42 pm" */
export const clock = (at: string) =>
  new Date(at).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })

const STATUS_WORDS: Record<string, string> = {
  PLACED: 'placed',
  ACCEPTED: 'accepted',
  PREPARING: 'being cooked',
  OUT_FOR_DELIVERY: 'on the way',
  DELIVERED: 'delivered',
  CANCELLED: 'cancelled',
}

/** The server's text as we show it. It writes "Rs 300" and "PREPARING", which suit other
 * assistants and being read aloud, not the eye. */
export function pretty(text: string) {
  return text
    .replace(/\bRs (\d+)/g, (_, amount) => rupees(Number(amount)))
    .replace(/\breaching DELIVERED\b/g, 'delivered')
    .replace(/\b[A-Z]+(?:_[A-Z]+)*\b/g, (word) => STATUS_WORDS[word] ?? word)
    .replace(/\bnonveg\b/g, 'non-veg')
}

/** "25 min" or "8 h 10 min" until then. */
export function timeLeft(until: string, now: number) {
  const minutes = Math.max(1, Math.ceil((Date.parse(until) - now) / 60_000))
  const hours = Math.floor(minutes / 60)
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`
}

/** Restaurants keep India time, wherever the screen is. */
export const indiaTime = (at: string) =>
  new Date(at).toLocaleTimeString('en-IN', {
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'Asia/Kolkata',
  })
