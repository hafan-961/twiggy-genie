// Below the question at the start: three dishes, for who doesn't know what to ask for.
import type { DishesControl } from '../useDishes.ts'
import { link } from '../useRoute.ts'
import { count } from '../words.ts'
import type { Shop } from './Buy.tsx'
import { onePerKind, picks } from './choose.ts'
import DishCard from './DishCard.tsx'
import { NotYet } from './Page.tsx'
import { fullRows } from './rows.ts'

export default function Picks({ food, shop }: { food: DishesControl; shop: Shop }) {
  const { dishes } = food
  if (dishes?.length === 0) return null // Genie says why, if you ask
  const { heading, chosen } = picks(dishes ?? [])
  const spans = fullRows(chosen.length, [3, 3, 1])
  return (
    <section className="picks">
      <div className="over-dishes">
        <h2>{dishes ? heading : 'Near you now'}</h2>
        {dishes && (
          <a className="link" href={link.dishes}>
            All {count(onePerKind(dishes, 'rating').length, 'dish', 'dishes')}
          </a>
        )}
      </div>
      {dishes ? (
        <ul className="dishes">
          {chosen.map(({ why, dish }, index) => (
            <DishCard key={dish.id} dish={dish} why={why} shop={shop} style={spans[index]} />
          ))}
        </ul>
      ) : (
        <NotYet food={food} />
      )}
    </section>
  )
}
