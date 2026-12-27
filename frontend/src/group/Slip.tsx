// One slip in the middle of the table: before a friend joins, and once the group is over.
import { useEffect, type ReactNode } from 'react'
import { Logo } from '../parts.tsx'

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
