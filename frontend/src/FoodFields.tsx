// Diet, city, allergies and budget: the same fields at signup and in the profile.
import type { ChangeEvent } from 'react'
import { ALLERGENS, CITIES, DIETS } from './options.ts'
import type { FoodValues } from './types.ts'

type Props<T> = { value: T; onChange: (value: T) => void }

export default function FoodFields<T extends FoodValues>({ value, onChange }: Props<T>) {
  const set =
    (field: keyof FoodValues) => (event: ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
      onChange({ ...value, [field]: event.target.value })
  const toggle = (allergen: string) => () => {
    const has = value.allergens.includes(allergen)
    const allergens = has
      ? value.allergens.filter((a) => a !== allergen)
      : [...value.allergens, allergen]
    onChange({ ...value, allergens })
  }
  return (
    <>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-sm">
          Diet
          <select className="input mt-1" required value={value.diet} onChange={set('diet')}>
            {!value.diet && <option value="">Choose…</option>}
            {DIETS.map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          City
          <select className="input mt-1" value={value.city} onChange={set('city')}>
            {CITIES.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
      </div>
      <fieldset className="text-sm">
        <legend>Allergies</legend>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
          {ALLERGENS.map(([id, name]) => (
            <label key={id} className="flex items-center gap-1.5">
              <input type="checkbox" checked={value.allergens.includes(id)} onChange={toggle(id)} />
              {name}
            </label>
          ))}
        </div>
      </fieldset>
      <label className="block text-sm">
        Address (optional)
        <input className="input mt-1" maxLength={300} value={value.address} onChange={set('address')} />
      </label>
      <label className="block text-sm">
        Budget per order in rupees (optional)
        <input
          className="input mt-1"
          type="number"
          min="1"
          value={value.default_budget}
          onChange={set('default_budget')}
        />
      </label>
    </>
  )
}
