// What there is to know about a dish, said the same way everywhere.
import type { Dish } from '../types.ts'
import { allergenName, dishName, inWords } from '../words.ts'

export const contains = ({ allergens }: Dish) =>
  allergens.length ? `Contains ${inWords(allergens.map(allergenName), 'and')}` : ''

/** The dataset's 0 to 5, in words that say what they measure. "Mild" and "spicy" in the chat
 * mean up to 2 and from 4. */
export const spiceWords = (level: number) =>
  ['Not spicy', 'Mildly spicy', 'Mildly spicy', 'Medium spicy', 'Spicy'][level] ?? 'Very spicy'

export const minutes = (dish: Dish) => `${dish.eta_minutes ?? dish.prep_minutes} min`
export const stars = (dish: Dish) => `★ ${dish.rating.toFixed(1)}`

/** "large", or nothing: which one of the dish it is. */
export const size = (dish: Dish) => dishName(dish.name).size.toLowerCase()
