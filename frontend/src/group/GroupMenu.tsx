// The dishes a friend can choose from. The server leaves out what doesn't suit the group.
import { useState } from 'react'
import type { Shop } from '../food/Buy.tsx'
import Buy from '../food/Buy.tsx'
import { byCuisine, fitting, kindOf, onePerKind, onePerPlace, WISHES } from '../food/choose.ts'
import Eating from '../food/Eating.tsx'
import Page, { Ghosts } from '../food/Page.tsx'
import Pick from '../food/Pick.tsx'
import { fullRows } from '../food/rows.ts'
import { size, spiceWords, stars } from '../food/say.ts'
import { useClosing } from '../food/useClosing.ts'
import { Button, Dialog, IconButton, Mark } from '../parts.tsx'
import Picture from '../Picture.tsx'
import type { Dish } from '../types.ts'
import { count, rupees } from '../words.ts'

const ASKED = WISHES.slice(0, 2) // the kind of food and the price. How long it takes isn't told
const ANYTHING = [0, 0, 0]

type Props = { host: string; dishes: Dish[] | null; shop: Shop }

export default function GroupMenu({ host, dishes, shop }: Props) {
  const [wish, setWish] = useState(ANYTHING)
  const [text, setText] = useState('')
  const [kind, setKind] = useState('') // the dish that is open
  const all = dishes ?? []
  const words = text.toLowerCase().split(/\s+/).filter(Boolean)
  const wished = fitting(all, wish)
  const having = (about: (dish: Dish) => string[]) =>
    wished.filter((dish) =>
      about(dish).some((each) => words.every((word) => each.toLowerCase().includes(word))),
    )
  // "Masala dosa" is the dish, not any masala from the Dosa Hub. Unless there is nothing else.
  const named = having((dish) => [dish.name, dish.restaurant_name, dish.cuisine])
  const found = named.length
    ? named
    : having((dish) => [`${dish.name} ${dish.restaurant_name} ${dish.cuisine}`])
  const kinds = onePerKind(found, 'rating')
  const mine = new Map(shop.items.map((item) => [item.dish_id, item.quantity]))
  const howMany = (name: string) =>
    all.reduce((sum, dish) => sum + (kindOf(dish) === name ? (mine.get(dish.id) ?? 0) : 0), 0)
  // What is open stays whole, whatever else was typed.
  const makers = all.filter((dish) => kindOf(dish) === kind)
  const fit = found.filter((dish) => kindOf(dish) === kind)

  return (
    <>
      <Page title={`Order with ${host}`}>
        <h1 className="wish" tabIndex={-1}>
          I feel like{' '}
          {ASKED.map(({ name, choices }, index) => (
            <Pick
              key={name}
              name={name}
              value={wish[index]}
              choices={choices.map(({ label, fits }) => ({
                label,
                useful: all.some(fits) && !all.every(fits),
              }))}
              onPick={(choice) => setWish(wish.map((old, i) => (i === index ? choice : old)))}
            />
          ))}
        </h1>
        <p className="sub">
          Every dish here suits the group's food rules. If you have an allergy, check what a dish
          contains before you add it.
        </p>
        <input
          type="search"
          className="field find"
          aria-label="Search dishes and restaurants"
          placeholder="Search dishes and restaurants"
          maxLength={60}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        {!dishes && <Ghosts />}
        {dishes && (
          <p className={kinds.length ? 'sr-only' : 'sub'} role="status">
            {kinds.length
              ? count(kinds.length, 'dish', 'dishes')
              : all.length
                ? 'Nothing fits all of that.'
                : 'No restaurant can take an order for this group right now.'}
          </p>
        )}
        {all.length > 0 && !kinds.length && (
          <div className="ways">
            <Button
              onClick={() => {
                setWish(ANYTHING)
                setText('')
              }}
            >
              Show all dishes
            </Button>
          </div>
        )}
        {byCuisine(kinds).map((group) => {
          // One or two would fill the page, so they keep the size they have among others.
          const spans = fullRows(Math.max(group.kinds.length, 4), [4, 3, 2])
          return (
            <section key={group.cuisine} className="course">
              <div className="over-dishes">
                <h2>{group.cuisine}</h2>
              </div>
              <ul className="dishes small">
                {group.kinds.map((dish, index) => {
                  const name = kindOf(dish)
                  const prices = found.filter((d) => kindOf(d) === name).map((d) => d.price)
                  const has = howMany(name)
                  return (
                    <li key={name} className="dish" style={spans[index]}>
                      <div className="words">
                        <h3>
                          <Mark type={dish.veg_type} />
                          <button type="button" aria-haspopup="dialog" onClick={() => setKind(name)}>
                            {name}
                          </button>
                        </h3>
                        <p>from {rupees(Math.min(...prices))}</p>
                        {has > 0 && <p className="why">You added {has}</p>}
                      </div>
                      <div className="photo">
                        <Picture dish={name} />
                      </div>
                    </li>
                  )
                })}
              </ul>
            </section>
          )
        })}
      </Page>
      <Dialog
        open={kind !== ''}
        onClose={() => setKind('')}
        label={kind}
        className="kind-dialog"
      >
        {kind && (
          <Places
            kind={kind}
            dishes={fit.length ? fit : makers}
            shop={shop}
            onClose={() => setKind('')}
          />
        )}
      </Dialog>
    </>
  )
}

type PlacesProps = { kind: string; dishes: Dish[]; shop: Shop; onClose: () => void }

/** One dish, and who makes it: the cheapest one each place has, and any other they already added. */
function Places({ kind, dishes, shop, onClose }: PlacesProps) {
  const cheapest = onePerPlace(dishes, 'price')
  const added = dishes.filter(
    (dish) => shop.items.some((item) => item.dish_id === dish.id) && !cheapest.includes(dish),
  )
  return (
    <div className="inside">
      <header>
        <h2 tabIndex={-1}>{kind}</h2>
        <IconButton label="Close" icon="cross" onClick={onClose} />
      </header>
      {dishes.length === 0 && <p>Nobody can make this for the group any more.</p>}
      <ul>
        {[...added, ...cheapest].map((dish) => (
          <Place key={dish.id} dish={dish} shop={shop} />
        ))}
      </ul>
    </div>
  )
}

function Place({ dish, shop }: { dish: Dish; shop: Shop }) {
  const { shut, soon } = useClosing(dish)
  return (
    <li className={shut ? 'shut' : ''}>
      <div>
        <p className="place">
          <b>{dish.restaurant_name}</b>
          <span>
            {rupees(dish.price)}, {stars(dish)}
            {size(dish) && `, ${size(dish)}`}
          </span>
        </p>
        <Eating dish={dish} spice={spiceWords(dish.spice_level)} />
        {soon && <p className="closing">{soon}</p>}
      </div>
      <Buy dish={dish} shop={shop} look="plain" />
    </li>
  )
}
