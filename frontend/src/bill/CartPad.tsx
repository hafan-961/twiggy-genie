// The cart: the dishes, what they cost, and the one next step. As tall as what is in it.
import { useState } from 'react'
import { problemOf } from '../api.ts'
import { Button, Icon, Quantity } from '../parts.tsx'
import Picture from '../Picture.tsx'
import type { CartItem, CartView } from '../types.ts'
import { dishName, pretty, rupees } from '../words.ts'
import { allergies } from './allergies.ts'
import type { BillProps } from './Bill.tsx'
import BudgetBar from './BudgetBar.tsx'
import Charges from './Charges.tsx'

type Refusal = { id: string; why: string } | null

/** Why a dish has to go: it stopped fitting the profile. The server's warning names it. */
function whyNot({ warnings }: CartView, { name, dish_id }: CartItem) {
  const start = `Remove ${name} (${dish_id}): `
  return warnings.find((warning) => warning.startsWith(start))?.slice(start.length)
}

// Outside the component, so that it stays the same function and runs once for each new line.
const bringIntoView = (line: HTMLLIElement | null) => line?.scrollIntoView({ block: 'nearest' })

type LinesProps = {
  cart: CartView
  settling: boolean
  refused: Refusal
  onChange: (dishId: string, quantity: number) => void
}

function Lines({ cart, settling, refused, onChange }: LinesProps) {
  // What is added from now on gets written in, so that you see where it went.
  const [before] = useState(() => cart.items.map((item) => item.dish_id))
  return (
    <ul className="lines">
      {cart.items.map((item) => {
        const { dish_id, name, quantity, price, line_total } = item
        const { dish, size } = dishName(name)
        const about = [size, quantity > 1 && `${rupees(price)} each`].filter(Boolean).join(', ')
        const isNew = !before.includes(dish_id)
        const blocked = whyNot(cart, item)
        const why = blocked ?? (refused?.id === dish_id ? refused.why : '')
        return (
          <li
            key={dish_id}
            className={isNew ? 'new' : ''}
            ref={isNew ? bringIntoView : undefined}
          >
            <p className="name">
              <Picture dish={dish} />
              {dish}
              {about && <small>{about}</small>}
            </p>
            <div className="many">
              <button
                type="button"
                className="delete"
                aria-label={`Delete ${name}`}
                title="Delete"
                disabled={settling}
                onClick={() => onChange(dish_id, 0)}
              >
                <Icon name="bin" size={20} />
              </button>
              <Quantity
                name={name}
                value={quantity}
                disabled={settling}
                onChange={(value) => onChange(dish_id, value)}
              />
              <span className="amount">{rupees(line_total)}</span>
            </div>
            {why && (
              <div className="why">
                <p role="alert">{pretty(why)}</p>
                {blocked && (
                  <Button
                    kind="quiet"
                    aria-label={`Remove ${name}`}
                    disabled={settling}
                    onClick={() => onChange(dish_id, 0)}
                  >
                    Remove
                  </Button>
                )}
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

type Props = Pick<
  BillProps,
  'cart' | 'problem' | 'busy' | 'settling' | 'onReload' | 'onQuantity' | 'onReview' | 'onEdit'
>

const NOTHING = { unlabelled: '', isnt: '', warnings: [] } // to say about an empty cart

export default function CartPad({ cart, problem, busy, settling, ...on }: Props) {
  const [checking, setChecking] = useState(false)
  const [refused, setRefused] = useState<Refusal>(null)
  const filled = Boolean(cart?.items.length)

  async function change(id: string, quantity: number) {
    setRefused(null)
    try {
      await on.onQuantity(id, quantity)
    } catch (error) {
      const { title, text } = problemOf(error)
      setRefused({ id, why: `${title}. ${text}` })
    }
  }

  async function review() {
    setChecking(true)
    await on.onReview()
    setChecking(false)
  }

  let about = 'Empty for now. Tap Add on a dish.'
  if (!cart) about = problem ? "It didn't load." : 'Getting your cart…'
  else if (filled) {
    about = `From ${cart.restaurant_name}`
    if (cart.eta_minutes) about += `, about ${cart.eta_minutes} minutes`
  }
  const limit = cart?.limits.max_total
  const { unlabelled, isnt, warnings } = cart && filled ? allergies(cart) : NOTHING
  return (
    <section className="bill" aria-busy={!cart && !problem}>
      <h2 tabIndex={-1}>Your cart</h2>
      <p className="sub">{about}</p>
      {unlabelled && (
        <p className="note unsure">
          <Icon name="unsure" size={18} />
          {unlabelled} {isnt} on the restaurants' labels. Ask them to be sure.
        </p>
      )}
      {warnings
        .filter((warning) => !warning.startsWith('Remove ')) // those are at their dish
        .map((warning) => (
          <p key={warning} className="note">
            {pretty(warning)}
          </p>
        ))}
      {problem && (
        <div className="trouble" role="alert">
          <p>{problem}</p>
          <Button onClick={on.onReload}>Try again</Button>
        </div>
      )}
      {!cart && !problem && <div className="ghost" />}
      {cart && (
        <Lines
          cart={cart}
          settling={settling}
          refused={problem ? null : refused}
          onChange={change}
        />
      )}
      {cart && filled && (
        <div className="sum">
          <Charges total={cart.total} />
          <BudgetBar cart={cart} onSet={() => on.onEdit('budget')} />
          <Button
            kind="main"
            busy={checking && 'Checking…'}
            disabled={busy && !checking}
            onClick={review}
          >
            {limit && cart.total > limit ? 'Review anyway' : 'Review order'}
          </Button>
        </div>
      )}
    </section>
  )
}
