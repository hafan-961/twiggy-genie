// Restaurants to choose from. Tapping one shows its menu. A closed one is grey and can't be tapped.
import Picture from '../Picture.tsx'
import type { RestaurantList } from '../types.ts'
import { useNow } from '../useNow.ts'
import { indiaTime, timeLeft } from '../words.ts'

type Props = { list: RestaurantList; busy: boolean; onSay: (text: string) => void }

/** An open one closes after a while, and a closed one opens. */
function hours(place: RestaurantList['restaurants'][number], now: number) {
  const { closed, opens_at, closes_at } = place
  if (closed) {
    if (!opens_at) return { shut: true, text: 'Closed' }
    if (now < Date.parse(opens_at)) {
      const text = `Closed. Opens ${indiaTime(opens_at)}, in ${timeLeft(opens_at, now)}`
      return { shut: true, text }
    }
    return { shut: false, text: 'Open now' }
  }
  if (!closes_at) return { shut: false, text: '' }
  if (now >= Date.parse(closes_at)) return { shut: true, text: 'Closed' }
  return { shut: false, text: `Closes in ${timeLeft(closes_at, now)}` }
}

export default function RestaurantCards({ list, busy, onSay }: Props) {
  const now = useNow()
  return (
    <div className="offer">
      <ul className="places">
        {list.restaurants.map((place) => {
          const { id, name, cuisine, rating, eta_minutes, dish } = place
          const { shut, text } = hours(place, now)
          return (
            <li key={id} className={shut ? 'shut' : ''}>
              <button
                type="button"
                disabled={busy || shut}
                onClick={() => onSay(`Show the menu of ${name}`)}
              >
                <Picture dish={dish.replace(/ \((Special|Combo|Regular|Large)\)$/, '')} />
                <b>{name}</b>
                <span className="rating">
                  <span aria-hidden="true">★</span>
                  <span className="sr-only">Rated</span> {rating.toFixed(1)}
                </span>
                <span>{cuisine}</span>
                {!shut && eta_minutes !== undefined && <span>{eta_minutes} min delivery</span>}
                {text && <span className="hours">{text}</span>}
                <span>No minimum order</span>
              </button>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
