// The bill: the cart, the order to say yes to, or the order on its way.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { IconButton } from '../parts.tsx'
import type { ProfileField } from '../start/ProfilePanel.tsx'
import type { CartView, Waiting } from '../types.ts'
import type { OrderControl } from '../useOrder.ts'
import { pretty, rupees } from '../words.ts'
import CartPad from './CartPad.tsx'
import Confirm from './Confirm.tsx'
import Tracker from './Tracker.tsx'

export type BillProps = {
  cart: CartView | null // null until it has loaded
  /** Why the cart couldn't be loaded. */
  problem: string
  onReload: () => void
  /** 0 removes the dish. Throws an ApiError if the server refuses. */
  onQuantity: (dishId: string, quantity: number) => Promise<void>
  onRestoreLimit: () => void
  waiting: Waiting
  /** Genie is answering something, so the bill can't ask as well. */
  busy: boolean
  /** Genie is answering the bill: the order must not change now. */
  settling: boolean
  onReview: () => Promise<void>
  onConfirm: () => Promise<void>
  onCancel: () => Promise<void>
  following: OrderControl
  /** Opens the profile at this field. */
  onEdit: (field: ProfileField) => void
  /** Closes the bill next to the page. The sheet on a phone has its own cross. */
  onHide?: () => void
  /** A slip above the cart. */
  above?: ReactNode
  /** Friends who added this dish, in a group order: "Ravi 2". Or empty. */
  addedBy: (dishId: string) => string
  /** What lies on the table below the cart. */
  below?: ReactNode
}

export default function Bill(props: BillProps) {
  const { cart, waiting, following, onHide, above, below } = props
  const { id, order } = following
  const filled = Boolean(cart?.items.length)

  // An order can be on its way while the next one is being put together. Then a small slip
  // above the bill goes from one to the other.
  const both = filled && id !== null && !waiting
  const [tracking, setTracking] = useState(false)
  if (tracking && !both) setTracking(false) // next time, the cart comes first

  // When the focused button is gone because its question was answered, go on from the new
  // heading. If the focus is anywhere else, such as in the message box, leave it there.
  const box = useRef<HTMLDivElement>(null)
  const inside = useRef(false)
  useEffect(() => {
    if (inside.current && document.activeElement === document.body) {
      box.current?.querySelector('h2')?.focus()
    }
  })

  let bill = null // the cart, unless there is something to say yes to or to follow
  const asking = cart && filled && waiting
  if (asking) {
    bill = <Confirm {...props} key={waiting} cart={cart} again={waiting === 'second yes'} />
  } else if (id !== null && (!filled || tracking)) {
    bill = <Tracker key={id} following={following} hasCart={filled} />
  }
  return (
    <div
      ref={box}
      className="bills"
      onFocus={() => {
        inside.current = true
      }}
      onBlur={() => {
        inside.current = false
      }}
    >
      {onHide && (
        <div className="over">
          {(asking || !bill) && <p>Nothing is ordered until you say yes.</p>}
          <IconButton label="Close your cart" icon="cross" onClick={onHide} />
        </div>
      )}
      {both && (
        <button type="button" className="other" onClick={() => setTracking(!tracking)}>
          {tracking
            ? `Your cart, ${rupees(cart?.total ?? 0)}`
            : `Order ${id} is ${pretty(order?.status ?? 'PLACED')}`}
          <b>{tracking ? 'Back' : 'Track'}</b>
        </button>
      )}
      {!bill && above}
      {bill ?? <CartPad {...props} />}
      {!bill && below}
    </div>
  )
}
