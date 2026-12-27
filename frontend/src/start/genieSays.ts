import type { NewProfile } from '../types.ts'
import { allergenName, firstName, inWords } from '../words.ts'
import { missing } from './food.ts'

const EATS: Record<string, string> = {
  veg: 'veg',
  jain: 'Jain',
  eggetarian: 'eggetarian',
  nonveg: 'everything',
}

/** What Genie says while someone creates an account: it asks for what is still missing. */
export function genieSays(form: NewProfile) {
  const { name, diet, allergens, address } = form
  const wrong = missing(form)
  const you = firstName(name)
  if (!you) return "Hi, I'm Genie. What should I call you?"
  if (!diet) return `Nice to meet you, ${you}. What do you eat?`
  if (!address.trim()) {
    const none = inWords(allergens.map(allergenName))
    const avoid = allergens.length > 2 ? `${allergens.length} things to avoid` : none && `no ${none}`
    return `Got it, ${you}: ${EATS[diet]}${avoid && `, ${avoid}`}. Where do I bring it?`
  }
  if (wrong.pin_code) return `And the pin code there, ${you}?`
  if (wrong.phone) return `What's your phone number, ${you}?`
  if (wrong.budget) return `And how much for one order, ${you}?`
  return `That's all I need, ${you}.`
}
