// What someone eats and where it goes: asked at the start, and again in the profile.
import type { ReactNode } from 'react'
import { ALLERGENS, CITIES, DIETS } from '../options.ts'
import { Icon, Mark } from '../parts.tsx'
import type { FoodValues } from '../types.ts'
import { allergenName, inWords, isLabelled } from '../words.ts'
import { Field } from './Field.tsx'
import type { FoodErrors } from './food.ts'

type Props = {
  value: FoodValues
  errors: FoodErrors
  onChange: (changed: Partial<FoodValues>) => void
}
type FoodProps = Props & {
  title?: ReactNode // a real heading, where this is the first question on the screen
  cityNote?: string
}

export function FoodFields({
  value,
  errors,
  onChange,
  title = 'What do you eat?',
  cityNote,
}: FoodProps) {
  const toggle = (allergen: string) => {
    const { allergens } = value
    onChange({
      allergens: allergens.includes(allergen)
        ? allergens.filter((each) => each !== allergen)
        : [...allergens, allergen],
    })
  }
  const chosen = value.allergens.length
  const unlabelled = inWords(value.allergens.filter((id) => !isLabelled(id)).map(allergenName))
  return (
    <>
      <fieldset
        role="radiogroup"
        aria-required="true"
        aria-invalid={errors.diet ? true : undefined}
        aria-describedby={errors.diet ? 'diet-note' : undefined}
      >
        <legend className="ask">{title}</legend>
        {errors.diet && (
          <p id="diet-note" className="wrong">
            {errors.diet}
          </p>
        )}
        <div className="diets">
          {DIETS.map(({ id, name, mark }) => (
            <label key={id}>
              <input
                type="radio"
                name="diet"
                checked={value.diet === id}
                onChange={() => onChange({ diet: id })}
              />
              {/* The name says it all, so a screen reader can skip the mark. */}
              <span aria-hidden="true">
                {mark && <Mark type={mark} big />}
              </span>
              {name}
              <span className="picked">
                <Icon name="tick" size={14} />
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="ask">
          Anything to avoid?
          {chosen > 0 && <span className="chosen"> {chosen} chosen</span>}
        </legend>
        <div className="allergens">
          {ALLERGENS.map(([id, name]) => (
            <label key={id}>
              <input
                type="checkbox"
                checked={value.allergens.includes(id)}
                onChange={() => toggle(id)}
              />
              <Icon name="tick" size={14} />
              {name}
            </label>
          ))}
        </div>
        <p role="status" className="hint unsure-note">
          {unlabelled && (
            <>
              <Icon name="unsure" size={18} />
              <span>
                Restaurants don't label {unlabelled}. I leave out dishes with {unlabelled} in their
                name, but I can't be sure about the rest.
              </span>
            </>
          )}
        </p>
      </fieldset>
      <div>
        <label className="ask" htmlFor="city">
          City
        </label>
        <div className="around city">
          <select
            id="city"
            className="field"
            value={value.city}
            onChange={(event) => onChange({ city: event.target.value })}
          >
            {CITIES.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
          <Icon name="down" size={18} />
        </div>
        <p role="status" className="hint">
          {cityNote}
        </p>
      </div>
    </>
  )
}

export function AddressAndBudget({ value, errors, onChange }: Props) {
  return (
    <>
      <Field
        name="address"
        label="Address"
        error={errors.address}
        aria-required="true"
        autoComplete="address-line1"
        maxLength={300}
        value={value.address}
        onChange={(event) => onChange({ address: event.target.value })}
      />
      <Field
        name="budget"
        label={
          <>
            Budget for one order<span className="sr-only"> in rupees</span>
          </>
        }
        hint="I'll ask you before going over it."
        error={errors.budget}
        aria-required="true"
        inputMode="numeric"
        autoComplete="off"
        value={value.default_budget}
        onChange={(event) =>
          onChange({ default_budget: event.target.value.replace(/\D/g, '').slice(0, 6) })
        }
      >
        <span className="rupee">₹</span>
      </Field>
    </>
  )
}
