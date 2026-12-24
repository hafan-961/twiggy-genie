// What the labels say about someone's allergies, and what no label says. Never mix the two up:
// it could make them ill.
import { asLabelled } from '../start/food.ts'
import type { CartView } from '../types.ts'
import { allergenName, inWords, isLabelled } from '../words.ts'

export function allergies({ limits, warnings }: CartView) {
  const all = [...new Set(limits.allergens.map(asLabelled))] // "peanuts" is "peanut" there
  const others = all.filter((id) => !isLabelled(id)).map(allergenName)
  const names = inWords(others, 'and')
  const many = others.length > 1 || /[^su]s$/.test(names) // "mushrooms", but not "citrus"
  return {
    labelled: inWords(all.filter(isLabelled).map(allergenName)), // "soy or egg"
    unlabelled: names && names[0].toUpperCase() + names.slice(1), // "Fish and sesame"
    isnt: many ? "aren't" : "isn't",
    // The server says it too, at more length. Its other warnings stay.
    warnings: names
      ? warnings.filter((warning) => !warning.startsWith("Dishes aren't labelled for"))
      : warnings,
  }
}
