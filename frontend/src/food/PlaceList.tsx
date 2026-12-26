// Restaurants to choose from. A closed one is grey and can't be chosen.
import { useContext, type ReactNode } from 'react'
import Picture from '../Picture.tsx'
import type { RestaurantList } from '../types.ts'
import { useNow } from '../useNow.ts'
import { link } from '../useRoute.ts'
import { dishName, indiaTime, timeLeft } from '../words.ts'
import { Diet, photoOf } from './placePhotos.ts'

export type Place = RestaurantList['restaurants'][number]

/** An open one closes after a while, and a closed one opens. */
function hours({ closed, opens_at, closes_at }: Place, now: number) {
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

type Props = {
  places: Place[]
  /** What tapping one does. Without it, it opens the restaurant's page. */
  onPick?: (place: Place) => void
  busy?: boolean
}

export default function PlaceList({ places, onPick, busy }: Props) {
  const now = useNow()
  const diet = useContext(Diet)
  return (
    // Three next to each other, or two if that leaves no hole in the last row
    <ul className={`places ${places.length % 3 && places.length % 2 === 0 ? 'pairs' : ''}`}>
      {places.map((place) => {
        const { shut, text } = hours(place, now)
        const inside: ReactNode = (
          <>
            <Picture dish={photoOf(place.id, diet, dishName(place.dish).dish)} />
            <span>
              <b>{place.name}</b>
              <small>
                <span aria-hidden="true">★</span>
                <span className="sr-only">Rated</span> {place.rating.toFixed(1)}, {place.cuisine}
                {!shut && place.eta_minutes !== undefined && `, ${place.eta_minutes} min`}
              </small>
              {text && <small className="hours">{text}</small>}
            </span>
          </>
        )
        return (
          <li key={place.id} className={shut ? 'shut' : ''}>
            {onPick || shut ? (
              <button type="button" disabled={busy || shut} onClick={() => onPick?.(place)}>
                {inside}
              </button>
            ) : (
              <a href={link.restaurant(place.id)}>{inside}</a>
            )}
          </li>
        )
      })}
    </ul>
  )
}
