// Below the question at the start, for who doesn't know what to ask for: three dishes for this moment,
// if there are any, and three that are the best at something.
import type { DishesControl } from '../useDishes.ts'
import { link } from '../useRoute.ts'
import { count } from '../words.ts'
import type { Shop } from './Buy.tsx'
import { forNow, onePerKind, picks } from './choose.ts'
import DishCard from './DishCard.tsx'
import { Nothing, NotYet } from './Page.tsx'
import { fullRows } from './rows.ts'
import { useForNow } from './useForNow.ts'

export default function Picks({ food, shop }: { food: DishesControl; shop: Shop }) {
  const { dishes: all, query, rules } = food
  const now = useForNow(query, rules)
  const dishes = now === undefined ? null : all // both rows at once, so that nothing jumps
  if (dishes?.length === 0) return <Nothing food={food} />
  const { heading, chosen } = picks(dishes ?? [])
  const spans = fullRows(chosen.length, [3, 3, 1])
  const suitable = now && dishes ? forNow(dishes, now.dish_ids, chosen) : []
  const best = (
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
  if (!now?.title || suitable.length < 3) return best
  return (
    <>
      <section className="picks for-now">
        <div className="over-dishes">
          <h2>{now.title}</h2>
        </div>
        <ul className="dishes">
          {suitable.map((dish, index) => (
            <DishCard key={dish.id} dish={dish} shop={shop} style={fullRows(3, [3, 3, 1])[index]} />
          ))}
        </ul>
      </section>
      {best}
    </>
  )
}
