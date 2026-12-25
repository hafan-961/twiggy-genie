// The order as Genie checked it, to say yes to. Nothing is ordered before that.
import { useEffect, useRef, useState } from 'react'
import { BIG_ORDER } from '../options.ts'
import { Button, Icon } from '../parts.tsx'
import Picture from '../Picture.tsx'
import type { CartView } from '../types.ts'
import { dishName, fromWhere, placesOf, pretty, rupees } from '../words.ts'
import { allergies } from './allergies.ts'
import type { BillProps } from './Bill.tsx'
import Charges from './Charges.tsx'

/** An order over budget or ₹2,000 needs a second yes, so the second question says why. */
function question({ items, total, requires, limits }: CartView, again: boolean) {
  const big = requires.includes('confirm_high_value')
  const budget = requires.includes('confirm_over_budget') ? limits.default_budget : null
  if (again && budget !== null) {
    const also = big ? ` We also double-check orders over ${rupees(BIG_ORDER)}.` : ''
    return {
      title: `${rupees(total - budget)} over budget`,
      text: `You set ${rupees(budget)}. This order is ${rupees(total)}.${also}`,
      yes: `Order anyway for ${rupees(total)}`,
    }
  }
  if (again && big) {
    return {
      title: `Over ${rupees(BIG_ORDER)}`,
      text: `We double-check big orders. This one is ${rupees(total)}.`,
      yes: `Order for ${rupees(total)}`,
    }
  }
  return { title: 'Ready to order?', text: fromWhere(items), yes: 'Confirm order' }
}

type Props = Pick<BillProps, 'busy' | 'onConfirm' | 'onCancel' | 'onEdit'> & {
  cart: CartView
  again: boolean // the second question
}

export default function Confirm({ cart, again, busy, onConfirm, onCancel, onEdit }: Props) {
  const [working, setWorking] = useState<'' | 'yes' | 'no'>('')
  const { title, text, yes } = question(cart, again)
  const { items, limits, eta_minutes } = cart
  const several = placesOf(items).length > 1
  const { labelled, unlabelled, warnings } = allergies(cart)

  // The buttons come up where the last one was, so a double tap would answer at once.
  const ready = useRef(false)
  useEffect(() => {
    const timer = setTimeout(() => {
      ready.current = true
    }, 600)
    return () => clearTimeout(timer)
  }, [])

  async function answer(which: 'yes' | 'no', send: () => Promise<void>) {
    if (!ready.current) return
    setWorking(which)
    await send()
    setWorking('')
  }

  return (
    <section className="bill">
      <h2 tabIndex={-1}>{title}</h2>
      <p className="sub">{text}</p>
      {/* More than one may have to scroll, also with the keyboard. */}
      <ul className="lines" tabIndex={items.length > 1 ? 0 : undefined} aria-label="Your dishes">
        {items.map(({ dish_id, name, restaurant_name, quantity, line_total }) => (
          <li key={dish_id}>
            <Picture dish={dishName(name).dish} />
            <p className="name">
              {quantity} × {name} <span className="amount">{rupees(line_total)}</span>
            </p>
            {several && <small>{restaurant_name}</small>}
          </li>
        ))}
      </ul>
      <div className="sum">
        <Charges total={cart.total} />
        <dl className="facts">
          <div>
            <dt>To</dt>
            <dd className="place">
              <span>{limits.address || limits.city}</span>
              <button
                type="button"
                aria-label="Change the address"
                onClick={() => onEdit('address')}
              >
                Change
              </button>
            </dd>
          </div>
          {eta_minutes !== null && (
            <div>
              <dt>Arrives</dt>
              <dd>In about {eta_minutes} minutes</dd>
            </div>
          )}
          {labelled && (
            <div>
              <dt>Labels say</dt>
              <dd className="known">
                <Icon name="tick" size={18} />
                No {labelled}
              </dd>
            </div>
          )}
          {unlabelled && (
            <div>
              <dt>Not on labels</dt>
              <dd className="known unsure">
                <Icon name="unsure" size={18} />
                {unlabelled}. Ask the {several ? 'restaurants' : 'restaurant'} to be sure.
              </dd>
            </div>
          )}
        </dl>
        {warnings.map((warning) => (
          <p key={warning} className="note">
            {pretty(warning)}
          </p>
        ))}
        <Button
          kind="main"
          busy={working === 'yes' && 'Placing your order…'}
          disabled={busy && !working}
          onClick={() => answer('yes', onConfirm)}
        >
          {yes}
        </Button>
        <Button
          kind="quiet"
          className="no"
          busy={working === 'no' && 'Cancelling…'}
          disabled={busy && !working}
          onClick={() => answer('no', onCancel)}
        >
          Cancel
        </Button>
      </div>
    </section>
  )
}
