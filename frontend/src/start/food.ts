import type { FoodValues } from '../types.ts'
import { isLabelled } from '../words.ts'

export type FoodErrors = Partial<Record<'diet' | 'address' | 'budget', string>>

/** What is still missing. In the order of the fields, and by their names. */
export function missing({ diet, address, default_budget }: FoodValues): FoodErrors {
  const errors: FoodErrors = {}
  if (!diet) errors.diet = 'Choose what you eat first, so I only show food that suits you.'
  if (!address.trim()) errors.address = 'Enter your address, so I know where to deliver.'
  if (!Number(default_budget)) errors.budget = 'Enter a budget of at least ₹1.'
  return errors
}

/** What was wrong, without the fields that have changed since. */
export function stillWrong<Errors extends FoodErrors>(errors: Errors, changed: object): Errors {
  const left = { ...errors }
  for (const field of Object.keys(changed)) {
    delete left[(field === 'default_budget' ? 'budget' : field) as keyof Errors]
  }
  return left
}

/** The food fields in the shape the server wants, once nothing is missing. */
export const toSend = ({ diet, city, allergens, address, default_budget }: FoodValues) => ({
  diet,
  city,
  allergens,
  address: address.trim(),
  default_budget: Number(default_budget),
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
