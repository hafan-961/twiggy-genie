// Every dish near you, to browse: all of them by cuisine, or the ones that fit a wish.
import { useRef } from 'react'
import { Button, Icon } from '../parts.tsx'
import type { Dish } from '../types.ts'
import type { DishesControl } from '../useDishes.ts'
import { count } from '../words.ts'
import type { Shop } from './Buy.tsx'
import {
  ANY,
  byCuisine,
  fitting,
  kindOf,
  onePerKind,
  places,
  WISHES,
  type Browsing,
  type Wish,
} from './choose.ts'
import Compare from './Compare.tsx'
import { KindCard } from './DishCard.tsx'
import OneDish from './OneDish.tsx'
import Page, { NotYet } from './Page.tsx'
import { fullRows } from './rows.ts'

type Props = {
  food: DishesControl
  shop: Shop
  browsing: Browsing
  onBrowse: (browsing: Browsing) => void
}

export default function DishesPage({ food, shop, browsing, onBrowse }: Props) {
  const { wish, opened } = browsing
  const all = food.dishes ?? []
  const found = fitting(all, wish)
  const kinds = onePerKind(found, 'rating')
  const wished = wish.some(Boolean)
  const choose = (index: number, choice: number) =>
    onBrowse({ wish: wish.map((old, i) => (i === index ? choice : old)), opened: [] })
  const open = (name: string) => ({
    open: opened.includes(name),
    onOpen: () => onBrowse({ wish, opened: [...opened, name] }),
  })
  // What decides among the places that make a dish: the time, if that is all they asked for
  const by = wish[2] && !wish[1] ? 'time' : ''
  return (
    <Page title="Dishes">
      <h1 className="wish" tabIndex={-1}>
        I feel like{' '}
        {WISHES.map(({ name, choices }, index) => (
          <Pick
            key={name}
            name={name}
            value={wish[index]}
            // Only what makes a difference: for a vegetarian neither "non-veg" nor "vegetarian"
            choices={choices.map(({ label, fits }) => ({
              label,
              useful: all.some(fits) && !all.every(fits),
            }))}
            onPick={(choice) => choose(index, choice)}
          />
        ))}
      </h1>
      {food.dishes ? (
        <p className="sub" role="status">
          {kinds.length
            ? `${count(kinds.length, 'dish', 'dishes')}${wished ? (kinds.length === 1 ? ' fits' : ' fit') : ''} near you`
            : wished
              ? 'Nothing fits all of that.'
              : 'Nothing near you suits you right now. Genie can say why.'}
        </p>
      ) : (
        <NotYet food={food} />
      )}
      {wished && !kinds.length && <Looser dishes={all} wish={wish} onWish={(next) => onBrowse({ wish: next, opened: [] })} />}
      {wished && kinds.length === 1 && <Only dishes={found} shop={shop} by={by || 'price'} />}
      {wished && kinds.length > 1 && (
        <Group kinds={kinds} from={found} by={by} few={8} {...open('all')} />
      )}
      {!wished &&
        byCuisine(kinds).map((group) => (
          <section key={group.cuisine} className="course">
            <Group
              title={group.cuisine}
              kinds={group.kinds}
              from={found}
              by=""
              few={4}
              {...open(group.cuisine)}
            />
          </section>
        ))}
    </Page>
  )
}

/** A choice in the middle of the sentence. */
function Pick({
  name,
  value,
  choices,
  onPick,
}: {
  name: string
  value: number
  choices: { label: string; useful: boolean }[]
  onPick: (choice: number) => void
}) {
  return (
    <label className="pick">
      {/* The select lies on top of these words, so that it is as wide as them. */}
      <span aria-hidden="true">
        {choices[value].label}
        <Icon name="down" size={22} />
      </span>
      <select
        aria-label={name}
        value={value}
        onChange={(event) => onPick(Number(event.target.value))}
      >
        {choices.map(({ label, useful }, index) =>
          useful || index === 0 || index === value ? (
            <option key={label} value={index}>
              {label}
            </option>
          ) : null,
        )}
      </select>
    </label>
  )
}

type LooserProps = { dishes: Dish[]; wish: Wish; onWish: (wish: Wish) => void }

/** Which one wish to give up, and what that brings. */
function Looser({ dishes, wish, onWish }: LooserProps) {
  const ways = WISHES.map(({ anything }, index) => {
    const without = wish.map((choice, i) => (i === index ? 0 : choice))
    const kinds = onePerKind(fitting(dishes, without), 'rating').length
    return { label: `${anything}: ${count(kinds, 'dish', 'dishes')}`, without, use: wish[index] && kinds }
  }).filter(({ use }) => use)
  if (ways.length === 0) ways.push({ label: 'All dishes', without: ANY, use: 1 })
  return (
    <div className="ways">
      {ways.map(({ label, without }) => (
        <Button
          key={label}
          onClick={(event) => {
            const page = event.currentTarget.closest('main')
            onWish(without)
            requestAnimationFrame(() => page?.querySelector('h1')?.focus()) // the button is gone
          }}
        >
          {label}
        </Button>
      ))}
    </div>
  )
}

/** Only one dish fits, so show who makes it. */
function Only({ dishes, shop, by }: { dishes: Dish[]; shop: Shop; by: 'price' | 'time' }) {
  const many = places(dishes)
  if (many > 1) return <Compare dishes={dishes} shop={shop} by={by} heading="h2" />
  return <OneDish dish={onePerKind(dishes, 'rating')[0]} shop={shop} places={1} heading="h2" />
}

type GroupProps = {
  title?: string
  kinds: Dish[]
  from: Dish[]
  by: string
  few: number
  open: boolean
  onOpen: () => void
}

function Group({ title, kinds, from, by, few, open, onOpen }: GroupProps) {
  const list = useRef<HTMLUListElement>(null)
  const shown = open ? kinds : kinds.slice(0, few)
  const spans = fullRows(shown.length, [4, 3, 2])
  function more() {
    onOpen()
    // The button is gone then. Go on from the first new one.
    requestAnimationFrame(() =>
      list.current?.children[few]?.querySelector('a')?.focus({ preventScroll: true }),
    )
  }
  const folded = shown.length < kinds.length
  return (
    <>
      {title && (
        <div className="over-dishes">
          <h2>{title}</h2>
          {folded && (
            <button type="button" className="link" aria-label={`Show all ${kinds.length} ${title} dishes`} onClick={more}>
              Show all {kinds.length}
            </button>
          )}
        </div>
      )}
      <ul className="dishes small" ref={list}>
        {shown.map((dish, index) => (
          <KindCard
            key={kindOf(dish)}
            dish={dish}
            lowest={Math.min(...from.filter((d) => kindOf(d) === kindOf(dish)).map((d) => d.price))}
            by={by}
            style={spans[index]}
            heading={title ? 'h3' : 'h2'}
          />
        ))}
      </ul>
      {folded && !title && (
        <div className="more">
          <Button onClick={more}>Show {kinds.length - few} more</Button>
        </div>
      )}
    </>
  )
}
