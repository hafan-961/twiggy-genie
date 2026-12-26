// Add, and then how many. Adding a dish doesn't order it: the bill still asks for a yes.
import { useEffect, useRef } from 'react'
import { Button, Icon, Quantity } from '../parts.tsx'
import type { CartItem, Dish, DishList } from '../types.ts'
import { rupees } from '../words.ts'
import { useClosing } from './useClosing.ts'

/** What goes along with a dish that Genie offered, so that what was said in the chat counts. */
export type Said = Pick<DishList, 'quantity' | 'exclude_allergens' | 'max_total' | 'sort'>

/** The cart, as every dish on the screen needs it. If the server refuses, a pop-up says why. */
export type Shop = {
  items: CartItem[]
  /** The order is being checked or placed, so it can't change now. */
  locked: boolean
  /** The id of the dish that is being added. */
  adding: string
  add: (dish: Dish, said?: Said) => void
  /** Sets the new number of a dish that is in the cart. 0 removes it. */
  change: (dishId: string, quantity: number) => void
}

type Props = {
  dish: Dish
  shop: Shop
  said?: Said
  /** plus: a round button on the photo. main: the one next step on the screen. first: the same,
   * for the best of a list. */
  look: 'plus' | 'plain' | 'first' | 'main'
}

export default function Buy({ dish, shop, said, look }: Props) {
  const { shut } = useClosing(dish)
  const quantity = shop.items.find((item) => item.dish_id === dish.id)?.quantity ?? 0

  // Add makes way for the quantity, and back. If the button you used is gone, its place takes over.
  const box = useRef<HTMLDivElement>(null)
  const inside = useRef(false)
  useEffect(() => {
    if (!inside.current || document.activeElement !== document.body) return
    const buttons = box.current!.querySelectorAll('button')
    buttons[buttons.length - 1].focus({ preventScroll: true })
  }, [quantity])

  const several = said && said.quantity > 1 ? ` ${said.quantity}` : ''
  const busy = shop.adding === dish.id
  const label = `Add${several} ${dish.name} from ${dish.restaurant_name}, ${rupees(dish.price)}`
  let button = (
    <Button
      kind={look === 'main' || look === 'first' ? 'main' : 'plain'}
      aria-label={label}
      disabled={shop.locked || shut}
      busy={busy && 'Adding…'}
      onClick={() => shop.add(dish, said)}
    >
      {shut ? 'Closed' : look === 'main' ? `Add${several} to cart` : `Add${several}`}
    </Button>
  )
  if (look === 'plus' && !shut) {
    button = (
      <button
        type="button"
        className={`round ${several && 'several'}`}
        aria-label={label}
        disabled={shop.locked}
        aria-disabled={busy || undefined}
        onClick={busy ? undefined : () => shop.add(dish, said)}
      >
        <Icon name="plus" size={22} />
        {several}
      </button>
    )
  }
  return (
    <div
      ref={box}
      className={`buy ${look}`}
      onFocus={() => {
        inside.current = true
      }}
      onBlur={() => {
        inside.current = false
      }}
    >
      {quantity ? (
        <Quantity
          name={dish.name}
          value={quantity}
          disabled={shop.locked || shut}
          onChange={(value) => shop.change(dish.id, value)}
        />
      ) : (
        button
      )}
    </div>
  )
}
