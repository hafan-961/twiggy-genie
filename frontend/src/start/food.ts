import type { NewProfile } from '../types.ts'
import { isLabelled } from '../words.ts'

export type ProfileErrors = Partial<Record<'name' | 'diet' | 'address' | 'budget', string>>

/** The server's rule (app/core/names.py): letters, and what stands between them. */
const NAME = /^[\p{L}\p{M} .'’\-\u200c\u200d]*$/u
export const LONGEST_NAME = 40

/** What is still missing or wrong, by the names of the fields. */
export function missing({ name, diet, address, default_budget }: NewProfile): ProfileErrors {
  const errors: ProfileErrors = {}
  if (!/\p{L}/u.test(name)) errors.name = 'Enter your name, so I know what to call you.'
  else if (!NAME.test(name)) errors.name = 'Use only letters in your name.'
  if (!diet) errors.diet = 'Choose what you eat, so I only show food that suits you.'
  if (!address.trim()) errors.address = 'Enter your address, so I know where to deliver.'
  if (!Number(default_budget)) errors.budget = 'Enter a budget of at least ₹1.'
  return errors
}

/** What was wrong, without the fields that have changed since. */
export function stillWrong<Errors extends ProfileErrors>(errors: Errors, changed: object): Errors {
  const left = { ...errors }
  for (const field of Object.keys(changed)) {
    delete left[(field === 'default_budget' ? 'budget' : field) as keyof Errors]
  }
  return left
}

/** The profile in the shape the server wants, once nothing is missing. */
export const toSend = ({ name, diet, city, allergens, address, default_budget }: NewProfile) => ({
  name: name.trim().replace(/\s+/g, ' '),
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
