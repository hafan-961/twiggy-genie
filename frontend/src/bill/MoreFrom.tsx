// Below the cart: what else its restaurant makes, as far as the money goes.
import { useSyncExternalStore } from 'react'
import type { Shop } from '../food/Buy.tsx'
import Buy from '../food/Buy.tsx'
import { kindOf, onePerKind } from '../food/choose.ts'
import Picture from '../Picture.tsx'
import type { CartView, Dish } from '../types.ts'
import { dishName, rupees } from '../words.ts'

const MOST = 3
/** On a short screen the cart itself comes first. In pixels: a cart without dishes and the heading
 * here, one dish in the cart, and one here. */
const [CART, LINE, ONE] = [470, 82, 66]
const roomFor = (items: number) =>
  Math.max(0, Math.min(MOST, Math.floor((window.innerHeight - CART - items * LINE) / ONE)))

const listen = (changed: () => void) => {
  window.addEventListener('resize', changed)
  return () => window.removeEventListener('resize', changed)
}

type Props = { cart: CartView; known: Dish[]; shop: Shop }

export default function MoreFrom({ cart, known, shop }: Props) {
  const room = useSyncExternalStore(listen, () => roomFor(cart.items.length))
  const { max_total, default_budget } = cart.limits
  const left = Math.min(max_total ?? Infinity, default_budget ?? Infinity) - cart.total
  const has = cart.items.map((item) => dishName(item.name).dish)
  const more = onePerKind(
    known.filter(
      (dish) =>
        dish.restaurant_id === cart.restaurant_id &&
        !has.includes(kindOf(dish)) &&
        (cart.limits.ignored || dish.price <= left),
    ),
    'rating',
  ).slice(0, room)
  if (cart.items.length === 0 || more.length === 0) return null
  return (
    <section className="more-from">
      <h2>More from {cart.restaurant_name}</h2>
      <ul>
        {more.map((dish) => (
          <li key={kindOf(dish)}>
            <Picture dish={kindOf(dish)} />
            <p>
              <b>{kindOf(dish)}</b>
              {rupees(dish.price)}, ★ {dish.rating.toFixed(1)}
            </p>
            <Buy dish={dish} shop={shop} look="plain" />
          </li>
        ))}
      </ul>
    </section>
  )
}
