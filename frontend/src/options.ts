import type { Provider, VegType } from './types.ts'

export const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
/** An area in each that everyone knows, as an example. */
export const KNOWN_AREA: Record<string, string> = {
  Bengaluru: 'Koramangala',
  Mumbai: 'Andheri West',
  Delhi: 'Lajpat Nagar',
  Hyderabad: 'Banjara Hills',
  Chennai: 'Adyar',
  Pune: 'Kothrud',
}
export const DIETS: { id: string; name: string; short: string; mark?: VegType }[] = [
  { id: 'veg', name: 'Vegetarian', short: 'Veg', mark: 'veg' },
  { id: 'jain', name: 'Jain', short: 'Jain', mark: 'veg' },
  { id: 'eggetarian', name: 'Eggetarian', short: 'Eggetarian', mark: 'egg' },
  // The server's "nonveg" has no restriction, so it is called what it does here.
  { id: 'nonveg', name: 'All (veg and non-veg)', short: 'All food' },
]
export const ALLERGENS: [string, string][] = [
  ['dairy', 'Dairy'],
  ['gluten', 'Gluten'],
  ['soy', 'Soy'],
  ['peanut', 'Peanut'],
  ['tree_nut', 'Tree nuts'],
  ['egg', 'Egg'],
  ['shellfish', 'Shellfish'],
  ['fish', 'Fish'],
]
export const PROVIDERS: Record<Provider, string> = { google: 'Google', facebook: 'Facebook', x: 'X' }
/** An order above this gets a second question. The server enforces it (HIGH_VALUE_LIMIT). */
export const BIG_ORDER = 2000
export const MOST_OF_ONE_DISH = 50
