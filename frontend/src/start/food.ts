import type { FoodValues } from '../types.ts'
import { isLabelled } from '../words.ts'

/** The food fields in the shape the server wants. No budget is null, not an empty text. */
export const toSend = ({ diet, city, allergens, address, default_budget }: FoodValues) => ({
  diet,
  city,
  allergens,
  address: address.trim(),
  default_budget: Number(default_budget) || null,
})

/** For what restaurants don't label, such as fish. */
export const onlyByName = (name: string) =>
  `Restaurants don't label ${name}. I only leave out dishes with ${name} in their name.`

/** Someone may say "peanuts" or "tree nuts" in the chat. The labels call them "peanut" and
 * "tree_nut". */
export function asLabelled(allergen: string) {
  const one = allergen.replace(/[ -]/g, '_').replace(/s$/, '')
  return isLabelled(one) ? one : allergen
}
