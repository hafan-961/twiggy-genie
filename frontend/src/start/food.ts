import type { NewProfile, Profile } from '../types.ts'
import { isLabelled } from '../words.ts'

export type ProfileErrors = Partial<
  Record<'name' | 'diet' | 'address' | 'pin_code' | 'phone' | 'budget', string>
>

/** The server's rule (app/core/names.py): letters, and what stands between them. */
const NAME = /^[\p{L}\p{M} .'’\-\u200c\u200d]*$/u
export const LONGEST_NAME = 40

/** These three are the server's as well (app/core/contact.py). */
export const LONGEST_LINE = 300
const isPinCode = (typed: string) => /^[1-9]\d{5}$/.test(typed)
const isPhone = (typed: string) => /^[6-9]\d{9}$/.test(typed)

/** Without the +91 or 0 in front, spaces and dashes: "+91 98765 43210" is "9876543210". A number
 * from another country keeps its +, or it could pass for one of ours. */
export function cleanPhone(typed: string) {
  const text = typed.replace(/[^\d+]/g, '')
  if (/^\+(?!91)/.test(text)) return text
  const digits = text.replace(/^(\+|00)91/, '').replace(/\D/g, '').replace(/^0+/, '')
  return digits.length > 11 ? digits.replace(/^91/, '') : digits
}

/** Digits and one point, for as long as they type: without the point, "500.50" becomes 50050. */
export function cleanBudget(typed: string) {
  const [rupees, ...paise] = typed.replace(/^\D+|[^\d.]/g, '').split('.')
  return rupees.slice(0, 6) + (paise.length ? '.' + paise.join('') : '')
}

/** "500.50" is 500. */
export const wholeRupees = (budget: string | number) => parseInt(String(budget), 10) || 0

/** What is still missing or wrong, by the names of the fields. */
export function missing(form: NewProfile): ProfileErrors {
  const { name, diet, address, pin_code, phone, default_budget } = form
  const errors: ProfileErrors = {}
  if (!/\p{L}/u.test(name)) errors.name = 'Enter your name, so I know what to call you.'
  else if (!NAME.test(name)) errors.name = 'Use only letters in your name.'
  if (!diet) errors.diet = 'Choose what you eat, so I only show food that suits you.'
  if (!address.trim()) errors.address = 'Enter your address, so I know where to deliver.'
  if (!isPinCode(pin_code)) errors.pin_code = 'Enter a pin code of 6 digits.'
  if (!isPhone(phone)) errors.phone = 'Enter a mobile number of 10 digits, starting with 6 to 9.'
  if (!wholeRupees(default_budget)) errors.budget = 'Enter a budget of at least ₹1.'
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

/** A saved profile as it stands in the form. What an old account never gave is empty. */
export const asForm = (profile: Profile): NewProfile => ({
  ...profile,
  pin_code: profile.pin_code ?? '',
  phone: profile.phone ?? '',
  default_budget: profile.default_budget ?? '',
})

/** The profile in the shape the server wants, once nothing is missing. */
export const toSend = (form: NewProfile) => ({
  name: form.name.trim().replace(/\s+/g, ' '),
  diet: form.diet,
  city: form.city,
  allergens: form.allergens,
  address: form.address.trim(),
  address_line2: form.address_line2.trim(),
  pin_code: form.pin_code,
  phone: form.phone,
  default_budget: wholeRupees(form.default_budget),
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
