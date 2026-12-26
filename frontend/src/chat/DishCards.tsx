// The dishes Genie offers: one large, one compared between places, or a few to choose from.
import { useRef, useState } from 'react'
import type { Said, Shop } from '../food/Buy.tsx'
import { kindOf, places } from '../food/choose.ts'
import Compare from '../food/Compare.tsx'
import DishCard from '../food/DishCard.tsx'
import OneDish from '../food/OneDish.tsx'
import { fullRows } from '../food/rows.ts'
import { Button } from '../parts.tsx'
import type { Dish } from '../types.ts'

const FEW = 3 // to begin with. Four are shown at once: "Show 1 more" would save nothing.

type Props = {
  dishes: Dish[]
  shop: Shop
  said?: Said
  /** Everything they can have, to say who else makes a dish. */
  known: Dish[]
}

export default function DishCards({ dishes: offered, shop, said, known }: Props) {
  // They may have changed their address since, and with it the way and the time.
  const dishes = offered.map((dish) => {
    const now = known.find(({ id }) => id === dish.id)
    return now ? { ...dish, distance_km: now.distance_km, eta_minutes: now.eta_minutes } : dish
  })
  // Whether "Show more" was used is kept for the tab, so that a reload doesn't fold the list up.
  const opened = `all-dishes ${dishes.map((dish) => dish.id).join()}`
  const [all, setAll] = useState(
    () => dishes.length <= FEW + 1 || sessionStorage.getItem(opened) !== null,
  )
  const cards = useRef<HTMLUListElement>(null)
  // Nor is a dish that is in the cart ever folded away.
  const inCart = (dish: Dish) => shop.items.some((item) => item.dish_id === dish.id)
  if (!all && dishes.slice(FEW).some(inCart)) setAll(true)

  const [first] = dishes
  if (!first) return null
  if (dishes.length === 1) {
    const makers = places(known.filter((dish) => kindOf(dish) === kindOf(first)))
    return <OneDish dish={first} shop={shop} said={said} places={makers} heading="h2" />
  }
  // The same dish from different places: the photo once, and what differs next to each other.
  const same = dishes.every((dish) => kindOf(dish) === kindOf(first))
  if (same && places(dishes) === dishes.length) {
    return <Compare dishes={dishes} shop={shop} said={said} heading="h2" />
  }

  const shown = all ? dishes : dishes.slice(0, FEW)
  const spans = fullRows(shown.length, [shown.length === 4 ? 4 : 3, 3, 1])
  return (
    <>
      <ul className="dishes" ref={cards}>
        {shown.map((dish, index) => (
          <DishCard key={dish.id} dish={dish} shop={shop} said={said} style={spans[index]} heading="h2" />
        ))}
      </ul>
      {!all && (
        <div className="more">
          <Button
            onClick={() => {
              sessionStorage.setItem(opened, '')
              setAll(true)
              // The button is gone then. Go on from the first new one.
              requestAnimationFrame(() =>
                cards.current?.children[FEW]?.querySelector('a')?.focus({ preventScroll: true }),
              )
            }}
          >
            Show {dishes.length - FEW} more
          </Button>
        </div>
      )}
    </>
  )
}
