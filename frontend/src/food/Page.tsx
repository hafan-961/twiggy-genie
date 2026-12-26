// A page to browse, in place of the chat. The chat stays as it was.
import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react'
import { Button, Icon, Notice } from '../parts.tsx'
import type { DishesControl } from '../useDishes.ts'
import { close, link } from '../useRoute.ts'

type Props = {
  title: string // of the browser's tab
  /** Opened from another page, so it has a cross to go back there. */
  closes?: boolean
  children: ReactNode
}

export default function Page({ title, closes, children }: Props) {
  const area = useRef<HTMLElement>(null)
  useLayoutEffect(() => {
    // Back brings you to where you were on the page.
    area.current!.scrollTop = history.state?.top ?? 0
    // Go on from the heading, so that a screen reader says what this is.
    area.current!.querySelector('h1')?.focus({ preventScroll: true })
  }, [])
  useEffect(() => {
    const before = document.title
    document.title = `${title}, ${before}`
    return () => {
      document.title = before
    }
  }, [title])
  const later = useRef(0)
  return (
    <main
      ref={area}
      className="page"
      onScroll={({ currentTarget }) => {
        const at = location.hash
        window.clearTimeout(later.current)
        later.current = window.setTimeout(() => {
          if (location.hash === at) history.replaceState({ top: currentTarget.scrollTop }, '')
        }, 150)
      }}
    >
      <div className="wide">
        {closes && (
          <button type="button" className="icon-btn close" aria-label="Close" title="Close" onClick={close}>
            <Icon name="cross" />
          </button>
        )}
        {children}
      </div>
    </main>
  )
}

/** While the dishes load, and if they don't. */
export function NotYet({ food }: { food: DishesControl }) {
  if (food.problem) {
    return (
      <Notice {...food.problem}>
        <Button onClick={food.reload}>Try again</Button>
      </Notice>
    )
  }
  return <Ghosts />
}

/** No dish at all, such as at night. */
export function Nothing({ food }: { food: DishesControl }) {
  return (
    <p className="sub nothing" role="status">
      {food.why ?? 'There is nothing you can order right now.'}{' '}
      <a className="link" href={link.restaurants}>
        See the restaurants
      </a>
    </p>
  )
}

/** Where the dishes will be. */
export function Ghosts() {
  return (
    <ul className="dishes" aria-hidden="true">
      {[1, 2, 3].map((each) => (
        <li key={each} className="dish ghost">
          <div className="words">
            <i />
            <i />
          </div>
          <div className="photo" />
        </li>
      ))}
    </ul>
  )
}
