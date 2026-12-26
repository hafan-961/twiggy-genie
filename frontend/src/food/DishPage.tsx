// The page of one dish: from one place, or compared between all that make it.
import type { DishesControl } from '../useDishes.ts'
import { link } from '../useRoute.ts'
import { slug } from '../words.ts'
import type { Shop } from './Buy.tsx'
import { BY, kindOf, places, type By } from './choose.ts'
import Compare from './Compare.tsx'
import OneDish from './OneDish.tsx'
import Page, { NotYet } from './Page.tsx'

type Props = {
  food: DishesControl
  shop: Shop
  /** The dish of one place. */
  id?: string
  /** Or the kind of dish, and what matters most. */
  kind?: string
  by?: string
}

export default function DishPage({ food, shop, id, kind, by }: Props) {
  const all = food.dishes ?? []
  const one = all.find((dish) => dish.id === id)
  const same = all.filter((dish) => (one ? kindOf(dish) === kindOf(one) : slug(kindOf(dish)) === kind))
  const only = one ?? (places(same) === 1 ? same[0] : undefined)
  if (same.length === 0) {
    return (
      <Page title="Dish" closes>
        <h1 tabIndex={-1}>{food.dishes ? "You can't order this right now" : 'One moment…'}</h1>
        {food.dishes ? (
          <p className="sub">
            Nobody open near you makes it, or it doesn't suit you.{' '}
            <a className="link" href={link.dishes}>
              See all dishes
            </a>
          </p>
        ) : (
          <NotYet food={food} />
        )}
      </Page>
    )
  }
  return (
    <Page title={kindOf(same[0])} closes>
      {only ? (
        <OneDish dish={only} shop={shop} places={places(same)} heading="h1" />
      ) : (
        <Compare
          dishes={same}
          shop={shop}
          by={BY.find((each): each is By => each === by)}
          heading="h1"
        />
      )}
    </Page>
  )
}
