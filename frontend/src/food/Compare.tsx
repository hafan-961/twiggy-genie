// One dish, and every place that makes it: the best one each has, for what matters most to you.
import { useState } from 'react'
import { Button } from '../parts.tsx'
import Picture from '../Picture.tsx'
import type { Dish } from '../types.ts'
import { rupees } from '../words.ts'
import { link } from '../useRoute.ts'
import Buy, { type Said, type Shop } from './Buy.tsx'
import { BY, kindOf, onePerPlace, type By } from './choose.ts'
import Eating from './Eating.tsx'
import { minutes, size, spiceWords, stars } from './say.ts'
import { useClosing } from './useClosing.ts'

const FEW = 3
const NAMES: Record<By, string> = { price: 'Lowest price', time: 'Fastest', rating: 'Best rated' }
const SHOWN: Record<By, (dish: Dish) => string> = {
  price: (dish) => rupees(dish.price),
  time: minutes,
  rating: stars,
}
/** What Genie sorts a list by */
const SAID = { price: 'price', eta_minutes: 'time', rating: 'rating' } as const

type Props = {
  dishes: Dish[] // of one kind
  shop: Shop
  said?: Said
  by?: By
  heading: 'h1' | 'h2'
}

export default function Compare({ dishes, shop, said, by: asked, heading }: Props) {
  const start = asked ?? SAID[said?.sort ?? 'price']
  const [by, setBy] = useState<By>(start)
  const [all, setAll] = useState(heading === 'h1') // a page has room for all of them
  const Heading = heading
  // "The first one", said in the chat, has to be the first one here. So keep Genie's order.
  const sorted = said?.sort && by === start ? dishes : onePerPlace(dishes, by)
  const levels = dishes.map((dish) => dish.spice_level).sort()
  const spices = [...new Set([levels[0], levels[levels.length - 1]].map(spiceWords))]
  const spice = spices.length > 1 ? `${spices[0]} to ${spices[1].toLowerCase()}` : undefined
  // What is true of all of them
  const both = {
    ...sorted[0],
    allergens: [...new Set(dishes.flatMap((dish) => dish.allergens))],
    jain_friendly: dishes.every((dish) => dish.jain_friendly),
  }
  return (
    <section className="one compare">
      <div className="photo">
        <Picture dish={kindOf(sorted[0])} />
      </div>
      <div>
        <Heading tabIndex={-1}>{kindOf(sorted[0])}</Heading>
        <Eating dish={both} spice={spice} />
        <div className="by" role="group" aria-label="What matters most">
          {BY.map((each) => (
            <button key={each} type="button" aria-pressed={each === by} onClick={() => setBy(each)}>
              {NAMES[each]}
            </button>
          ))}
        </div>
        <ul>
          {(all ? sorted : sorted.slice(0, FEW)).map((dish, index) => (
            <Row
              key={dish.restaurant_id}
              dish={dish}
              by={by}
              shop={shop}
              said={said}
              first={index === 0 && shop.items.length === 0}
            />
          ))}
        </ul>
        {heading === 'h2' && sorted.length > FEW && (
          <Button kind="quiet" aria-expanded={all} onClick={() => setAll(!all)}>
            {all ? 'Show fewer' : `Show all ${sorted.length} places`}
          </Button>
        )}
      </div>
    </section>
  )
}

type RowProps = { dish: Dish; by: By; shop: Shop; said?: Said; first: boolean }

function Row({ dish, by, shop, said, first }: RowProps) {
  const { shut, soon } = useClosing(dish)
  const others = BY.filter((each) => each !== by).map((each) => SHOWN[each](dish))
  return (
    <li className={shut ? 'shut' : ''}>
      <p>
        <a href={link.dish(dish.id)}>{dish.restaurant_name}</a>
        <span>{[...others, size(dish)].filter(Boolean).join(', ')}</span>
        {soon && <span className="closing">{soon}</span>}
      </p>
      <b>{SHOWN[by](dish)}</b>
      <Buy dish={dish} shop={shop} said={said} look={first ? 'first' : 'plain'} />
    </li>
  )
}
