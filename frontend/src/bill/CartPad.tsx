// The cart: the dishes, what they cost, and the one next step. As tall as what is in it.
import { useState } from 'react'
import { problemOf } from '../api.ts'
import { Button, Icon, Quantity } from '../parts.tsx'
import { DIETS } from '../options.ts'
import Picture from '../Picture.tsx'
import { asLabelled } from '../start/food.ts'
import type { ProfileField } from '../start/ProfilePanel.tsx'
import type { CartItem, CartView } from '../types.ts'
import {
  allergenName,
  capital,
  dishName,
  fromWhere,
  inWords,
  placesOf,
  pretty,
  rupees,
} from '../words.ts'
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
  addedBy: BillProps['addedBy']
}

function Lines({ cart, settling, refused, onChange, addedBy }: LinesProps) {
  // What is added from now on gets written in, so that you see where it went.
  const [before] = useState(() => cart.items.map((item) => item.dish_id))
  const several = placesOf(cart.items).length > 1
  return (
    <ul className="lines">
      {cart.items.map((item) => {
        const { dish_id, name, restaurant_name, quantity, price, line_total } = item
        const { dish, size } = dishName(name)
        const about = [several && restaurant_name, size, quantity > 1 && `${rupees(price)} each`]
          .filter(Boolean)
          .join(', ')
        const friends = addedBy(dish_id)
        const isNew = !before.includes(dish_id)
        const blocked = whyNot(cart, item)
        const why = blocked ?? (refused?.id === dish_id ? refused.why : '')
        return (
          <li
            key={dish_id}
            className={isNew ? 'new' : ''}
            ref={isNew ? bringIntoView : undefined}
          >
            <Picture dish={dish} />
            <p className="name">
              {dish} <span className="amount">{rupees(line_total)}</span>
            </p>
            <div className="many">
              <small>
                {about}
                {friends && <span className="by-friends">{friends}</span>}
              </small>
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

/** Nothing in it, so say what Genie goes by. */
function Empty({ cart: { limits }, onEdit }: { cart: CartView; onEdit: BillProps['onEdit'] }) {
  const { diet, allergens, default_budget, address, city } = limits
  const avoided = [...new Set(allergens.map(asLabelled))].map(allergenName)
  const facts: { what: string; is: string; field: ProfileField }[] = [
    { what: 'Food', is: DIETS.find(({ id }) => id === diet)?.short ?? diet, field: 'diet' },
    { what: 'Allergies', is: capital(inWords(avoided, 'and')) || 'None set', field: 'diet' },
    { what: 'Budget', is: default_budget ? rupees(default_budget) : 'None set', field: 'budget' },
    { what: 'Deliver to', is: address || city, field: 'address' },
  ]
  return (
    <section className="bill">
      <h2 tabIndex={-1}>Your cart is empty</h2>
      <p className="sub">Tap + on a dish to add it.</p>
      <div className="sum">
        <h3>Genie keeps to</h3>
        <dl className="facts">
          {facts.map(({ what, is, field }) => (
            <div key={what}>
              <dt>{what}</dt>
              <dd className="place">
                <span>{is}</span>
                <button
                  type="button"
                  aria-label={`Change: ${what.toLowerCase()}`}
                  onClick={() => onEdit(field)}
                >
                  Change
                </button>
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  )
}

type Props = Pick<
  BillProps,
  'cart' | 'problem' | 'busy' | 'settling' | 'onReload' | 'onQuantity' | 'onReview' | 'onEdit'
  | 'onRestoreLimit' | 'addedBy'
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

  if (cart && !filled) return <Empty cart={cart} onEdit={on.onEdit} />

  let about = ''
  if (!cart) about = problem ? "It didn't load." : 'Getting your cart…'
  else if (filled) {
    about = fromWhere(cart.items)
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
          addedBy={on.addedBy}
        />
      )}
      {cart && filled && (
        <div className="sum">
          <Charges total={cart.total} />
          <BudgetBar
            cart={cart}
            onSet={() => on.onEdit('budget')}
            onRestore={on.onRestoreLimit}
          />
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
