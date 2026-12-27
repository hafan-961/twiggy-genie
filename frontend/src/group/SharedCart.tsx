// The host's cart as a friend sees it: who added what. Only their own can be changed.
import Picture from '../Picture.tsx'
import { Button, Quantity } from '../parts.tsx'
import { dishName, rupees } from '../words.ts'
import type { GuestView } from './types.ts'
import { asWho } from './who.ts'

type Props = {
  view: GuestView
  total: number // of their own dishes
  onQuantity: (dishId: string, quantity: number) => void
  /** They have chosen. */
  onDone: () => void
  finishing: boolean
}

export default function SharedCart({ view, total, onQuantity, onDone, finishing }: Props) {
  const { host, items } = view
  return (
    <section className="bill">
      <h2 tabIndex={-1}>{host}'s cart</h2>
      <p className="sub">
        {items.length
          ? `Only ${asWho(host)} can place the order.`
          : 'Nothing in it yet. Tap a dish to add it.'}
      </p>
      <ul className="lines" aria-label="What is in the cart">
        {items.map(({ dish_id, name, restaurant_name, price, quantity, mine, added_by }) => {
          const { dish, size } = dishName(name)
          const who = added_by.map((each) => `${each.you ? 'You' : each.name} ${each.quantity}`)
          return (
            <li key={dish_id}>
              <Picture dish={dish} />
              <p className="name">
                {dish} <span className="amount">{rupees(price * quantity)}</span>
              </p>
              <div className="many">
                <small>
                  {[restaurant_name, size].filter(Boolean).join(', ')}
                  <span className="by-friends">{who.join(', ')}</span>
                </small>
                {mine > 0 && (
                  <Quantity name={name} value={mine} onChange={(value) => onQuantity(dish_id, value)} />
                )}
              </div>
            </li>
          )
        })}
      </ul>
      {total > 0 && (
        <div className="sum">
          <p className="total">
            Your dishes <b>{rupees(total)}</b>
          </p>
          <Button kind="main" busy={finishing && 'One moment…'} onClick={onDone}>
            I'm done
          </Button>
        </div>
      )}
    </section>
  )
}
