// One slip in the middle of the table: before a friend joins, when they have chosen, and once the
// group is over.
import { useEffect, type ReactNode } from 'react'
import { Button, Logo } from '../parts.tsx'
import { rupees } from '../words.ts'
import type { GuestView } from './types.ts'
import { asWho } from './who.ts'

export function Slip({ title, children }: { title: string; children: ReactNode }) {
  useEffect(() => {
    if (title) document.querySelector<HTMLElement>('.join h1')?.focus()
  }, [title])
  return (
    <main className="join">
      <div className="slip">
        <p className="who">
          <Logo size={30} /> Twiggy Genie
        </p>
        {title && <h1 tabIndex={-1}>{title}</h1>}
        {children}
      </div>
    </main>
  )
}

type DoneProps = { view: GuestView; total: number; busy: boolean; onChange: () => void }

/** They have chosen. The page keeps looking, so it also says when the order is placed. */
export function Done({ view, total, busy, onChange }: DoneProps) {
  const mine = view.items.filter((line) => line.mine > 0)
  return (
    <Slip title={`You're done, ${view.name}`}>
      <p>
        {mine.length
          ? `Your dishes are in the cart. Now ${asWho(view.host)} places the order.`
          : 'You have no dishes in the cart.'}
      </p>
      {mine.length > 0 && (
        <ul className="chosen" aria-label="Your dishes">
          {mine.map((line) => (
            <li key={line.dish_id}>
              <span>
                {line.mine} × {line.name}
              </span>
              {rupees(line.mine * line.price)}
            </li>
          ))}
          <li>
            <b>Your dishes</b>
            <b>{rupees(total)}</b>
          </li>
        </ul>
      )}
      <Button busy={busy && 'One moment…'} onClick={onChange}>
        Change my dishes
      </Button>
    </Slip>
  )
}

/** The end, for whoever has the link. */
export function Over({ placed }: { placed: boolean }) {
  return (
    <Slip title={placed ? 'The order is placed' : 'This group order has ended'}>
      <p>
        {placed
          ? 'Nothing more can be added. Your friend can tell you when the food arrives.'
          : 'Ask your friend for a new link.'}
      </p>
      <a className="btn" href="#/">
        Go to Twiggy
      </a>
    </Slip>
  )
}
