// What was only said in the chat: "No dairy" or "Only veg", and the words that take it back.
import { DIETS } from '../options.ts'
import { allergenName, capital } from '../words.ts'

/** Something this chat leaves out, on top of the profile. */
export type ChatRule = { allergen: string } | { diet: string }

const shortDiet = (diet: string) => DIETS.find(({ id }) => id === diet)?.short ?? diet

export const ruleName = (rule: ChatRule) =>
  'diet' in rule ? `Only ${shortDiet(rule.diet).toLowerCase()}` : `No ${allergenName(rule.allergen)}`

/** Read by app/core/allowing.py. */
export function takenBack(rule: ChatRule) {
  if ('diet' in rule) return `It doesn't have to be ${shortDiet(rule.diet).toLowerCase()}`
  const name = allergenName(rule.allergen)
  return `${capital(name)} ${name.endsWith('nuts') ? 'are' : 'is'} fine again`
}
