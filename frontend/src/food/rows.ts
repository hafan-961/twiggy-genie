import type { CSSProperties, RefObject } from 'react'

/** As few rows as it takes, each of them full: 5 dishes in rows of 3 become 3 and 2, not a row with
 * a hole. */
function rows(count: number, most: number) {
  const needed = Math.ceil(count / most)
  const least = Math.floor(count / needed)
  return Array.from({ length: needed }, (_, row) => least + (row < count % needed ? 1 : 0))
}

/** How much of the row each dish takes, in twelfths. For a wide page, a narrower one and a phone,
 * between which food.css chooses. */
export function fullRows(count: number, [wide, narrow, phone]: [number, number, number]) {
  const [w, n, p] = [wide, narrow, phone].map((most) =>
    rows(count, most).flatMap((size) => Array<string>(size).fill(`span ${12 / size}`)),
  )
  return w.map((_, i) => ({ '--wide': w[i], '--narrow': n[i], '--phone': p[i] }) as CSSProperties)
}

/** Go on from the first new dish. The keyboard would otherwise be behind all of them. */
export const toFirstNew = (list: RefObject<HTMLUListElement | null>, few: number) =>
  requestAnimationFrame(() =>
    list.current?.children[few]?.querySelector('a')?.focus({ preventScroll: true }),
  )
