// Dishes to choose from. Adding one doesn't order it: the bill still asks for a yes.
import { useEffect, useRef, useState } from 'react'
import { ApiError, problemOf } from '../api.ts'
import { Button, Icon, Mark, Notice, Quantity } from '../parts.tsx'
import Picture from '../Picture.tsx'
import type { Dish, DishList, Problem } from '../types.ts'
import { allergenName, dishName, inWords, rupees, timeLeft, VEG_WORDS } from '../words.ts'
import { useNow } from '../useNow.ts'
import type { ChatProps } from './Chat.tsx'

const FEW = 3 // to begin with. Four are shown at once: "Show 1 more" would save nothing.

type Props = Pick<ChatProps, 'items' | 'restaurant' | 'onAdd' | 'onQuantity'> & {
  list: DishList
  /** The order is being checked or placed, so it can't change now. */
  locked: boolean
}

/** The dataset's 0 to 5, in words that say what they measure. "Mild" and "spicy" in the chat
 * mean up to 2 and from 4. */
const spice = (level: number) =>
  ['Not spicy', 'Mildly spicy', 'Mildly spicy', 'Medium spicy', 'Spicy'][level] ?? 'Very spicy'

/** Focuses the last button of a card: Add, or one more. The page moves no more than it must. */
function focusCard(card?: Element) {
  const buttons = card?.querySelectorAll('button')
  buttons?.[buttons.length - 1].focus({ preventScroll: true })
  card?.scrollIntoView({ block: 'nearest' })
}

export default function DishCards({ list, items, restaurant, locked, onAdd, onQuantity }: Props) {
  const { dishes } = list
  // Whether "Show more" was used is kept for the tab, so that a reload doesn't fold the list up.
  const opened = `all-dishes ${dishes.map((dish) => dish.id).join()}`
  const [all, setAll] = useState(
    () => dishes.length <= FEW + 1 || sessionStorage.getItem(opened) !== null,
  )
  const [adding, setAdding] = useState<Dish | null>(null)
  const [other, setOther] = useState<{ dish: Dish; mine: string } | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const cards = useRef<HTMLUListElement>(null)
  const notice = useRef<HTMLDivElement>(null)

  const now = useNow()
  const quantityOf = (dish: Dish) => items.find((item) => item.dish_id === dish.id)?.quantity ?? 0
  const onBill = dishes.filter(quantityOf).map((dish) => dish.id).join()
  // Nor is a dish that is in the cart ever folded away.
  if (!all && dishes.slice(FEW).some(quantityOf)) setAll(true)

  // Add makes way for the quantity and back, and "Show more" for more cards. The button you used
  // is gone then, so the focus goes to the card that you'd look at next.
  const next = useRef(-1) // its place in the list
  useEffect(() => {
    if (next.current >= 0) focusCard(cards.current?.children[next.current])
    next.current = -1
  }, [onBill, all])

  useEffect(() => {
    if (!other && !problem) return
    notice.current?.focus({ preventScroll: true })
    notice.current?.scrollIntoView({ block: 'nearest' })
  }, [other, problem])

  async function add(dish: Dish, replace = false) {
    setProblem(null)
    setAdding(dish)
    next.current = dishes.indexOf(dish)
    try {
      await onAdd(dish, list, replace)
      setOther(null)
    } catch (error) {
      next.current = -1
      const elsewhere = error instanceof ApiError && error.code === 'DIFFERENT_RESTAURANT'
      setOther(elsewhere ? { dish, mine: restaurant || 'another restaurant' } : null)
      setProblem(elsewhere ? null : problemOf(error))
    }
    setAdding(null)
  }

  async function change(dish: Dish, quantity: number) {
    setProblem(null)
    if (quantity === 0) next.current = dishes.indexOf(dish)
    try {
      await onQuantity(dish.id, quantity)
    } catch (error) {
      next.current = -1
      setProblem(problemOf(error))
    }
  }

  function keepMine(dish: Dish) {
    setOther(null)
    focusCard(cards.current?.children[dishes.indexOf(dish)])
  }

  return (
    <div className="offer">
      <ul className="dishes" ref={cards}>
        {(all ? dishes : dishes.slice(0, FEW)).map((dish) => {
          const quantity = quantityOf(dish)
          const { dish: name, size } = dishName(dish.name)
          const label = list.quantity > 1 ? `Add ${list.quantity}` : 'Add'
          // The server refuses it too. This only says so before you try.
          const shut = dish.closes_at !== null && now >= Date.parse(dish.closes_at)
          const closing =
            dish.closes_at !== null && !shut && Date.parse(dish.closes_at) - now <= 3_600_000
          return (
            <li key={dish.id} className={`dish ${quantity ? 'in' : ''} ${shut ? 'shut' : ''}`}>
              <div className="shot">
                <Picture dish={name} />
                <span className="rating">
                  <span aria-hidden="true">★</span>
                  <span className="sr-only">Rated</span> {dish.rating.toFixed(1)}
                </span>
                {quantity > 0 && (
                  <p className="added">
                    <Icon name="tick" size={14} />
                    In your cart
                  </p>
                )}
              </div>
              <h3>
                <Mark type={dish.veg_type} />
                <span className="sr-only">{VEG_WORDS[dish.veg_type]}</span>
                {name}
              </h3>
              <p className="from">
                {size ? `${size}, from` : 'From'} {dish.restaurant_name}
              </p>
              <p className="where">
                {dish.cuisine}, {dish.distance_km} km away in {dish.city}
              </p>
              <p className="time">
                {dish.eta_minutes === null ? (
                  `${dish.prep_minutes} min to cook`
                ) : (
                  <>
                    <b>{dish.eta_minutes} min</b> delivery, {dish.prep_minutes} of it cooking
                  </>
                )}
              </p>
              {closing && (
                <p className="closing">Closes in {timeLeft(dish.closes_at!, now)}</p>
              )}
              <p className="spice">
                {spice(dish.spice_level)}
                {dish.jain_friendly && <span className="jain">Jain-friendly</span>}
              </p>
              <p className={dish.allergens.length ? 'allergens has' : 'allergens'}>
                {dish.allergens.length
                  ? `Contains ${inWords(dish.allergens.map(allergenName), 'and')}`
                  : 'No allergens listed'}
              </p>
              <div className="buy">
                <p className="price">
                  {rupees(dish.price)}
                  {(quantity || list.quantity) > 1 && <small> each</small>}
                </p>
                <div className="act">
                  {quantity ? (
                    <Quantity
                      name={dish.name}
                      value={quantity}
                      disabled={locked || shut}
                      onChange={(next) => change(dish, next)}
                    />
                  ) : (
                    <Button
                      aria-label={`${label} ${dish.name} from ${dish.restaurant_name}`}
                      disabled={locked || shut}
                      busy={adding === dish && label}
                      onClick={() => add(dish)}
                    >
                      {shut ? 'Closed' : label}
                    </Button>
                  )}
                </div>
              </div>
            </li>
          )
        })}
      </ul>
      {!all && (
        <Button
          onClick={() => {
            next.current = FEW // the first new one
            sessionStorage.setItem(opened, '')
            setAll(true)
          }}
        >
          Show {dishes.length - FEW} more
        </Button>
      )}
      {(other || problem) && (
        <div ref={notice} role="alert" tabIndex={-1}>
          {other && (
            <Notice
              title="One order, one restaurant"
              text={`Your cart is from ${other.mine}. Start again with ${other.dish.name} from ${other.dish.restaurant_name}?`}
            >
              <Button
                disabled={locked}
                busy={adding === other.dish && 'Starting…'}
                onClick={() => add(other.dish, true)}
              >
                Start a new cart
              </Button>
              <Button kind="quiet" onClick={() => keepMine(other.dish)}>
                Keep mine
              </Button>
            </Notice>
          )}
          {problem && <Notice {...problem} />}
        </div>
      )}
    </div>
  )
}
