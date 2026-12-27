// Which dishes to show, and in which order. What someone may eat was decided on the server
// (app/core): every dish in these lists suits them and can be ordered now.
import type { Dish } from '../types.ts'
import { dishName } from '../words.ts'

/** "Jeera Rice (Large)" is a "Jeera Rice". */
export const kindOf = (dish: Dish) => dishName(dish.name).dish

/** What can matter most, and what decides between two that are the same in that. */
export type By = 'price' | 'time' | 'rating'
export const BY: By[] = ['price', 'time', 'rating']
const THEN: Record<By, By[]> = {
  price: ['price', 'rating', 'time'],
  time: ['time', 'rating', 'price'],
  rating: ['rating', 'price', 'time'],
}
/** Lower is better, also for the rating. */
const value: Record<By, (dish: Dish) => number> = {
  price: (dish) => dish.price,
  time: (dish) => dish.eta_minutes ?? 1e9,
  rating: (dish) => -dish.rating,
}
export const best = (by: By) => (a: Dish, b: Dish) => {
  for (const each of THEN[by]) {
    const difference = value[each](a) - value[each](b)
    if (difference) return difference
  }
  return a.id.localeCompare(b.id)
}

/** The first dish for each key. */
function firstOfEach(dishes: Dish[], key: (dish: Dish) => string) {
  const seen = new Map<string, Dish>()
  for (const dish of dishes) if (!seen.has(key(dish))) seen.set(key(dish), dish)
  return [...seen.values()]
}
/** The data has many of a dish at one restaurant, in several sizes. This keeps the best. */
export const onePerPlace = (dishes: Dish[], by: By) =>
  firstOfEach([...dishes].sort(best(by)), (dish) => dish.restaurant_id)
export const onePerKind = (dishes: Dish[], by: By) => firstOfEach([...dishes].sort(best(by)), kindOf)

/** Another size of a dish at its restaurant, the cheapest there is. */
export const otherSize = (dishes: Dish[], one: Dish) =>
  dishes
    .filter(
      (dish) =>
        dish.name !== one.name &&
        dish.restaurant_id === one.restaurant_id &&
        kindOf(dish) === kindOf(one),
    )
    .sort(best('price'))[0]

export const places = (dishes: Dish[]) => new Set(dishes.map((dish) => dish.restaurant_id)).size

const GOOD = 4.5
const WHY: Record<By, string> = { time: 'Fastest', price: 'Lowest price', rating: 'Top rated' }

/** Three dishes to start from, each the best at one thing. Whatever a label says is true of all the
 * dishes under the heading, so one that is the best at two things leaves room for another top rated
 * one. */
export function picks(dishes: Dish[]) {
  const meals = dishes.filter((dish) => dish.cuisine !== 'Desserts')
  const good = meals.filter((dish) => dish.rating >= GOOD)
  const enough = onePerKind(good, 'rating').length >= 3
  const from = enough ? good : meals.length ? meals : dishes
  const chosen: { why: string; dish: Dish }[] = []
  for (const by of ['time', 'price', 'rating', 'rating', 'rating'] as const) {
    if (chosen.length === 3) break
    const sorted = [...from].sort(best(by))
    const level = sorted.filter((dish) => value[by](dish) === value[by](sorted[0]))
    const others = level.filter((dish) => !chosen.some((one) => kindOf(one.dish) === kindOf(dish)))
    const elsewhere = others.find(
      (dish) => !chosen.some((one) => one.dish.restaurant_id === dish.restaurant_id),
    )
    const dish = elsewhere ?? others[0]
    if (dish) chosen.push({ why: WHY[by], dish })
  }
  return { heading: enough ? `Rated ${GOOD} and up near you` : 'Near you now', chosen }
}

/** Three dishes for this moment, in the order of the server. Other ones than in the row below, if
 * there are enough. */
export function forNow(dishes: Dish[], ids: string[], below: { dish: Dish }[]) {
  const suitable = ids.flatMap((id) => dishes.find((dish) => dish.id === id) ?? [])
  const kinds = below.map(({ dish }) => kindOf(dish))
  const others = suitable.filter((dish) => !kinds.includes(kindOf(dish)))
  return (others.length >= 3 ? others : suitable).slice(0, 3)
}

// --- "I feel like something spicy, up to ₹200, within 30 minutes" ---

type Choice = { label: string; fits: (dish: Dish) => boolean }
const any = (label: string): Choice => ({ label, fits: () => true })
export const WISHES: { name: string; anything: string; choices: Choice[] }[] = [
  {
    name: 'Kind of food',
    anything: 'Any kind of food',
    choices: [
      any('anything'),
      { label: 'something vegetarian', fits: (dish) => dish.veg_type === 'veg' },
      { label: 'something Jain-friendly', fits: (dish) => dish.jain_friendly },
      { label: 'something non-veg', fits: (dish) => dish.veg_type === 'nonveg' },
      // The same as "spicy" and "mild" in the chat (SPICE_FILTERS in app/agent/graph.py)
      { label: 'something spicy', fits: (dish) => dish.spice_level >= 4 },
      { label: 'something mild', fits: (dish) => dish.spice_level <= 2 },
      { label: 'something sweet', fits: (dish) => dish.cuisine === 'Desserts' },
    ],
  },
  {
    name: 'Price',
    anything: 'Any price',
    choices: [
      any('at any price'),
      ...[150, 200, 300].map((most) => ({
        label: `up to ₹${most}`,
        fits: (dish: Dish) => dish.price <= most,
      })),
    ],
  },
  {
    name: 'Delivery time',
    anything: 'Any delivery time',
    choices: [
      any('with no rush'),
      ...[25, 30, 40].map((most) => ({
        label: `within ${most} minutes`,
        fits: (dish: Dish) => dish.eta_minutes !== null && dish.eta_minutes <= most,
      })),
    ],
  },
]
/** Which choice of each of the three. 0 is any. */
export type Wish = number[]
export const ANY: Wish = [0, 0, 0]
export const fitting = (dishes: Dish[], wish: Wish) =>
  dishes.filter((dish) => WISHES.every(({ choices }, index) => choices[wish[index]].fits(dish)))

// Meals first. The dataset has no other cuisines (CUISINES in app/core/schemas.py).
const CUISINES = [
  ...['North Indian', 'South Indian', 'Biryani', 'Street Food'],
  ...['Chinese', 'Seafood', 'Healthy', 'Desserts'],
]
export const byCuisine = (kinds: Dish[]) =>
  CUISINES.map((cuisine) => ({
    cuisine,
    kinds: kinds.filter((dish) => dish.cuisine === cuisine),
  })).filter((group) => group.kinds.length > 0)

/** What was chosen on the dishes page, kept while another page is open. */
export type Browsing = { wish: Wish; opened: string[] }
export const NOTHING_CHOSEN: Browsing = { wish: ANY, opened: [] }
