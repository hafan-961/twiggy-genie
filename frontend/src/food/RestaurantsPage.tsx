// The restaurants near you, and the page of one with what it makes.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, problemOf } from '../api.ts'
import { Button, Notice } from '../parts.tsx'
import type { Problem } from '../types.ts'
import type { DishesControl } from '../useDishes.ts'
import { link } from '../useRoute.ts'
import { count } from '../words.ts'
import type { Shop } from './Buy.tsx'
import { kindOf, onePerKind, otherSize } from './choose.ts'
import DishCard from './DishCard.tsx'
import Page, { NotYet } from './Page.tsx'
import PlaceList, { type Place } from './PlaceList.tsx'
import { fullRows } from './rows.ts'

type Found = {
  restaurants: (Place & { matching_dishes: { name: string; closes_at: string | null }[] })[]
  closed: Place[]
}

/** `rules`: what else decides which ones there are, and how far. Another one gets a new list. */
export function RestaurantsPage({ avoid, rules }: { avoid: string[]; rules: string }) {
  const [found, setFound] = useState<{ open: Place[]; closed: Place[] } | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const query = new URLSearchParams([
    ['limit', '30'],
    ...avoid.map((each) => ['exclude_allergens', each]),
  ]).toString()
  const load = useCallback(() => {
    api<Found>(`/restaurants?${query}`).then(
      ({ restaurants, closed }) => {
        const open = restaurants.map((place) => {
          const [{ name: dish, closes_at }] = place.matching_dishes // a dish for its picture
          return { ...place, dish, closes_at }
        })
        setProblem(null)
        setFound({ open, closed: closed.map((place) => ({ ...place, closed: true })) })
      },
      (error) => setProblem(problemOf(error)),
    )
  }, [query])
  useEffect(load, [load, rules])

  const open = found?.open.length ?? 0
  return (
    <Page title="Restaurants">
      <h1 tabIndex={-1}>Restaurants near you</h1>
      {found && (
        <p className="sub">
          {open
            ? `${count(open, 'is open and delivers', 'are open and deliver')} to you. There is no minimum order.`
            : 'None that suits you is open right now.'}
        </p>
      )}
      {problem && (
        <Notice {...problem}>
          <Button onClick={load}>Try again</Button>
        </Notice>
      )}
      {found && <PlaceList places={[...found.open, ...found.closed]} />}
    </Page>
  )
}

const FEW = 6

export function RestaurantPage({ id, food, shop }: { id: string; food: DishesControl; shop: Shop }) {
  const [all, setAll] = useState(false)
  const list = useRef<HTMLUListElement>(null)
  const dishes = (food.dishes ?? []).filter((dish) => dish.restaurant_id === id)
  if (dishes.length === 0) {
    return (
      <Page title="Restaurant" closes>
        <h1 tabIndex={-1}>{food.dishes ? "You can't order here right now" : 'One moment…'}</h1>
        {food.dishes ? (
          <p className="sub">
            This restaurant is closed, or has nothing that suits you.{' '}
            <a className="link" href={link.restaurants}>
              See the others
            </a>
          </p>
        ) : (
          <NotYet food={food} />
        )}
      </Page>
    )
  }
  const [{ restaurant_name, cuisine, distance_km }] = dishes
  const kinds = onePerKind(dishes, 'rating')
  const shown = all ? kinds : kinds.slice(0, FEW)
  const spans = fullRows(shown.length, [3, 3, 1])
  return (
    <Page title={restaurant_name} closes>
      <h1 tabIndex={-1}>{restaurant_name}</h1>
      <p className="sub">
        {cuisine}, {distance_km} km away. {count(kinds.length, 'dish suits', 'dishes suit')} you, the
        best rated first.
      </p>
      <ul className="dishes" ref={list}>
        {shown.map((dish, index) => (
          <DishCard
            key={kindOf(dish)}
            dish={dish}
            also={otherSize(dishes, dish)}
            shop={shop}
            here
            style={spans[index]}
            heading="h2"
          />
        ))}
      </ul>
      {shown.length < kinds.length && (
        <div className="more">
          <Button
            onClick={() => {
              setAll(true)
              requestAnimationFrame(() =>
                list.current?.children[FEW]?.querySelector('a')?.focus({ preventScroll: true }),
              )
            }}
          >
            Show {kinds.length - FEW} more
          </Button>
        </div>
      )}
    </Page>
  )
}
