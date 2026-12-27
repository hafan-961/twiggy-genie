// One dish: its photo, its name and price, and what decides. The rest is on its own page.
import type { CSSProperties } from 'react'
import { Mark } from '../parts.tsx'
import Picture from '../Picture.tsx'
import type { Dish } from '../types.ts'
import { link } from '../useRoute.ts'
import { dishName, rupees, slug } from '../words.ts'
import Buy, { type Said, type Shop } from './Buy.tsx'
import { contains, minutes, size, spiceWords, stars } from './say.ts'
import { useClosing } from './useClosing.ts'

/** One below the heading that is above the list. */
type Level = 'h2' | 'h3'

type Props = {
  dish: Dish
  shop: Shop
  said?: Said
  why?: string // what it is the best at
  /** Another size of it, which has its own page */
  also?: Dish
  /** On the page of its restaurant, which needs no name then. */
  here?: boolean
  style?: CSSProperties
  heading?: Level
}

export default function DishCard(props: Props) {
  const { dish, shop, said, why, also, here, style, heading: Heading = 'h3' } = props
  const { shut, soon } = useClosing(dish)
  const from = here ? '' : dish.restaurant_name
  const about = [minutes(dish), from, size(dish)].filter(Boolean).join(', ')
  // Only what someone may not expect
  const mind = [dish.spice_level >= 4 && spiceWords(dish.spice_level), contains(dish)]
  return (
    <li className={`dish ${shut ? 'shut' : ''}`} style={style}>
      <div className="words">
        {why && <p className="why">{why}</p>}
        <Heading>
          <Mark type={dish.veg_type} />
          <a href={link.dish(dish.id)}>{dishName(dish.name).dish}</a>
          <span className="price">{rupees(dish.price)}</span>
        </Heading>
        <p>
          <strong>{stars(dish)}</strong>, {about}
        </p>
        {mind.some(Boolean) && <p className="mind">{mind.filter(Boolean).join('. ')}</p>}
        {also && (
          <p>
            Also{' '}
            <a className="link" href={link.dish(also.id)}>
              {size(also) || 'plain'} for {rupees(also.price)}
            </a>
          </p>
        )}
        {soon && <p className="closing">{soon}</p>}
      </div>
      <div className="photo">
        <Picture dish={dishName(dish.name).dish} />
        <Buy dish={dish} shop={shop} said={said} look="plus" />
      </div>
    </li>
  )
}

type KindProps = Pick<Props, 'dish' | 'style' | 'heading'> & { lowest: number; by: string }

/** A dish that several places may make. Tapping it compares them. */
export function KindCard({ dish, lowest, by, style, heading: Heading = 'h3' }: KindProps) {
  const { dish: name } = dishName(dish.name)
  return (
    <li className="dish" style={style}>
      <div className="words">
        <Heading>
          <Mark type={dish.veg_type} />
          <a href={link.kind(slug(name), by)}>{name}</a>
        </Heading>
        <p>from {rupees(lowest)}</p>
      </div>
      <div className="photo">
        <Picture dish={name} />
      </div>
    </li>
  )
}
