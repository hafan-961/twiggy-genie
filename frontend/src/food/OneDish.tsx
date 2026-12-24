// One dish from one place, with everything there is to know about it.
import Picture from '../Picture.tsx'
import type { Dish } from '../types.ts'
import { link } from '../useRoute.ts'
import { dishName, rupees, slug } from '../words.ts'
import Buy, { type Said, type Shop } from './Buy.tsx'
import Eating from './Eating.tsx'
import { size, stars } from './say.ts'
import { useClosing } from './useClosing.ts'

type Props = {
  dish: Dish
  shop: Shop
  said?: Said
  places: number // that make it
  /** The heading of a page, or one of several in the chat. */
  heading: 'h1' | 'h2'
}

export default function OneDish({ dish, shop, said, places, heading: Heading }: Props) {
  const { shut, soon } = useClosing(dish)
  const { dish: name } = dishName(dish.name)
  const which = size(dish)
  return (
    <section className={`one ${shut ? 'shut' : ''}`}>
      <div className="photo">
        <Picture dish={name} />
      </div>
      <div>
        <Heading tabIndex={-1}>{name}</Heading>
        <p className="price">
          {rupees(dish.price)}
          {which && <small> {which}</small>}
        </p>
        <p className="about">
          <strong>{stars(dish)}</strong> from{' '}
          <a href={link.restaurant(dish.restaurant_id)}>{dish.restaurant_name}</a>,{' '}
          {dish.distance_km} km away
          <br />
          {dish.eta_minutes === null ? (
            `${dish.prep_minutes} min to cook`
          ) : (
            <>
              <strong>{dish.eta_minutes} min</strong> to your door, {dish.prep_minutes} of it cooking
            </>
          )}
        </p>
        <Eating dish={dish} />
        {soon && <p className="closing">{soon}</p>}
        <div className="acts">
          <Buy dish={dish} shop={shop} said={said} look="main" />
          {places > 1 && (
            <a className="link" href={link.kind(slug(name))}>
              Compare all {places} places
            </a>
          )}
        </div>
      </div>
    </section>
  )
}
