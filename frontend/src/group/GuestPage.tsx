// The page of a friend who joined: the dishes that suit the group, and the shared cart. There is no
// way to order from here, and none on the server either.
import { useEffect, useRef, useState } from 'react'
import { problemOf } from '../api.ts'
import type { Shop } from '../food/Buy.tsx'
import { Button, Dialog, Icon, IconButton, Logo, Notice } from '../parts.tsx'
import type { CartItem, Problem } from '../types.ts'
import { useWide } from '../useWide.ts'
import { count, rupees } from '../words.ts'
import GroupMenu from './GroupMenu.tsx'
import SharedCart from './SharedCart.tsx'
import { Done, Over } from './Slip.tsx'
import type { GroupLine } from './types.ts'
import { useGuest } from './useGuest.ts'
import { asWho } from './who.ts'

const MOST_PIECES = 10 // of one dish. As in app/core/groups.py

export default function GuestPage({ secret }: { secret: string }) {
  const wide = useWide()
  const guest = useGuest(secret)
  const { view, dishes, problem, over } = guest
  const [popup, setPopup] = useState<Problem | null>(null)
  const [adding, setAdding] = useState('')
  const [open, setOpen] = useState(false) // the cart, on a phone
  const [finishing, setFinishing] = useState(false)
  const sheet = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (open) sheet.current?.querySelector('h2')?.focus()
  }, [open])

  if (over) return <Over placed={over.placed} />
  if (problem) {
    return (
      <main className="waiting">
        <Notice {...problem}>
          <Button onClick={guest.reload}>Try again</Button>
        </Notice>
      </main>
    )
  }
  if (!view) {
    return (
      <main className="waiting" aria-busy="true">
        <Logo size={72} steaming />
        <p className="sr-only" role="status">
          Loading
        </p>
      </main>
    )
  }

  async function set(dishId: string, quantity: number) {
    if (quantity > MOST_PIECES) {
      setPopup({ title: `${MOST_PIECES} is the most`, text: 'That is as many as you can add of one dish.' })
      return
    }
    try {
      await guest.set(dishId, quantity)
    } catch (error) {
      setPopup(problemOf(error))
    }
  }
  async function sayDone(done: boolean) {
    setFinishing(true)
    try {
      await guest.sayDone(done)
      setOpen(false)
    } catch (error) {
      setPopup(problemOf(error))
    }
    setFinishing(false)
  }
  const mine = view.items.filter((line) => line.mine > 0)
  const shop: Shop = {
    items: mine.map(asCartItem),
    locked: false,
    adding,
    async add(dish) {
      setAdding(dish.id)
      await set(dish.id, 1)
      setAdding('')
    },
    change: (dishId, quantity) => void set(dishId, quantity),
  }
  const many = mine.reduce((sum, line) => sum + line.mine, 0)
  const total = mine.reduce((sum, line) => sum + line.mine * line.price, 0)
  const trouble = (
    <Dialog open={popup !== null} onClose={() => setPopup(null)} label={popup?.title ?? ''} className="limit">
      {popup && (
        <Notice {...popup}>
          <Button onClick={() => setPopup(null)}>Close</Button>
        </Notice>
      )}
    </Dialog>
  )
  if (view.done) {
    return (
      <>
        <Done view={view} total={total} busy={finishing} onChange={() => void sayDone(false)} />
        {trouble}
      </>
    )
  }
  const cart = (
    <SharedCart
      view={view}
      total={total}
      onQuantity={(id, quantity) => void set(id, quantity)}
      onDone={() => void sayDone(true)}
      finishing={finishing}
    />
  )

  return (
    <div className="app guest with">
      <div className="talk">
        <header className="top">
          <p className="brand">
            <Logo size={34} />
            <span>Twiggy Genie</span>
          </p>
          <p className="right">
            Adding as&nbsp;<b>{view.name}</b>
          </p>
        </header>
        <GroupMenu host={asWho(view.host)} dishes={dishes} shop={shop} />
      </div>
      {wide ? (
        <aside className="side" aria-label="The shared cart">
          <div className="bills">{cart}</div>
        </aside>
      ) : (
        <section className="bill-bar" aria-label="The shared cart">
          <button type="button" className="what" title="Open the cart" onClick={() => setOpen(true)}>
            <b>
              {rupees(total)} <Icon name="down" size={18} />
            </b>
            {many ? `${count(many, 'dish', 'dishes')} from you` : 'Nothing from you yet'}
          </button>
          <Button kind="main" onClick={() => setOpen(true)}>
            See the cart
          </Button>
          <Dialog open={open} onClose={() => setOpen(false)} label="The shared cart" className="sheet">
            {open && (
              <div ref={sheet} className="paper">
                <div className="bills">{cart}</div>
                <IconButton label="Close" icon="cross" className="close" onClick={() => setOpen(false)} />
              </div>
            )}
          </Dialog>
        </section>
      )}
      {trouble}
    </div>
  )
}

/** What a dish's own buttons need: how many of it are this friend's. */
const asCartItem = (line: GroupLine): CartItem => ({
  ...line,
  quantity: line.mine,
  line_total: line.mine * line.price,
  restaurant_id: '',
  veg_type: 'veg',
  allergens: [],
})
