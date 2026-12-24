// What it is like to eat.
import { Mark } from '../parts.tsx'
import type { Dish } from '../types.ts'
import { VEG_WORDS } from '../words.ts'
import { contains, spiceWords } from './say.ts'

/** A chilli, to say what the bar is of, and one step filled for each level. */
function Spice({ level }: { level: number }) {
  return (
    <span className={level ? 'heat' : 'heat none'}>
      <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M15.500 8.500c3 0 4.800 2 4.300 4.600C18.800 18.600 11.500 22 3.500 20.500c5.200-1.400 6.800-3.700 7.700-7.200.6-2.600 1.900-4.800 4.300-4.800ZM15.500 7.800c0-2.300 1.200-3.900 3.300-4.600l.7 1.700c-1.300.5-1.900 1.400-2 2.900Z" />
      </svg>
      {[1, 2, 3, 4, 5].map((step) => (
        <i key={step} className={step <= level ? 'on' : ''} />
      ))}
      {spiceWords(level)}
    </span>
  )
}

/** Veg, egg or non-veg, how spicy, Jain, and what is in it. */
export default function Eating({ dish, spice }: { dish: Dish; spice?: string }) {
  return (
    <div className="eating">
      <p>
        <span className="kind">
          <Mark type={dish.veg_type} />
          {VEG_WORDS[dish.veg_type]}
        </span>
        {spice ? <span>{spice}</span> : <Spice level={dish.spice_level} />}
        {dish.jain_friendly && <span className="jain">Jain-friendly</span>}
      </p>
      <p className={dish.allergens.length ? 'has' : ''}>
        {contains(dish) || 'No allergens listed'}
      </p>
    </div>
  )
}
