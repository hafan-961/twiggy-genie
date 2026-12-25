import type { NewProfile } from '../types.ts'
import { allergenName, firstName, inWords } from '../words.ts'

const EATS: Record<string, string> = {
  veg: 'veg',
  jain: 'Jain',
  eggetarian: 'eggetarian',
  nonveg: 'everything',
}

/** What Genie says while someone creates an account: it asks for what is still missing. */
export function genieSays({ name, diet, allergens, address, default_budget }: NewProfile) {
  const you = firstName(name)
  if (!you) return "Hi, I'm Genie. What should I call you?"
  if (!diet) return `Nice to meet you, ${you}. What do you eat?`
  if (!address.trim()) {
    const none = inWords(allergens.map(allergenName))
    const avoid = allergens.length > 2 ? `${allergens.length} things to avoid` : none && `no ${none}`
    return `Got it, ${you}: ${EATS[diet]}${avoid && `, ${avoid}`}. Where do I bring it?`
  }
  if (!Number(default_budget)) return `And how much for one order, ${you}?`
  return `That's all I need, ${you}.`
}
