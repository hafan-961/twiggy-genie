// The bill on a phone: a bar that is always there, and opens.
import { useEffect, useRef, useState } from 'react'
import { Button, Dialog, Icon, IconButton } from '../parts.tsx'
import { isOver } from '../useOrder.ts'
import { orderTitle, rupees } from '../words.ts'
import Bill, { type BillProps } from './Bill.tsx'

type Props = BillProps & { open: boolean; onOpen: () => void; onClose: () => void }

export default function BillBar({ open, onOpen, onClose, ...bill }: Props) {
  const { cart, problem, waiting, busy, following } = bill
  const [checking, setChecking] = useState(false)
  const sheet = useRef<HTMLDivElement>(null)

  // Begin at the heading, so that a screen reader says what this is.
  useEffect(() => {
    if (open) sheet.current?.querySelector('h2')?.focus()
  }, [open])

  async function review() {
    setChecking(true)
    await bill.onReview()
    setChecking(false)
  }

  const count = cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0
  const { id, order } = following
  const { max_total, default_budget } = cart?.limits ?? {}
  // What the bar says, and its one button. It stays the same button, so it keeps the focus.
  let big = ''
  let small = 'Your cart is empty'
  let next: { label: string; go: () => void } | null = null
  if (cart && count > 0) {
    big = rupees(cart.total)
    small = count === 1 ? '1 dish' : `${count} dishes`
    if (cart.eta_minutes) small += `, about ${cart.eta_minutes} minutes`
    const over = max_total && cart.total > max_total
    next = { label: over ? 'Review anyway' : 'Review order', go: review }
    if (waiting) {
      small = 'Ready to order?'
      next = { label: 'Check and confirm', go: onOpen }
    }
  } else if (id !== null) {
    big = orderTitle(order?.status ?? 'PLACED')
    small = `Order ${id}`
    next = { label: order && isOver(order) ? 'View order' : 'Track order', go: onOpen }
  } else if (!cart) {
    small = problem ? "Your cart didn't load" : 'Getting your cart…'
    if (problem) next = { label: 'Try again', go: bill.onReload }
  }

  return (
    <section className={`bill-bar ${next ? '' : 'slim'}`} aria-label="Your bill">
      {big ? (
        <button type="button" className="what" title="Open your bill" onClick={onOpen}>
          <b>
            {big} <Icon name="down" size={18} />
          </b>
          {small}
        </button>
      ) : (
        <p className="what">{small}</p>
      )}
      {next && (
        <Button
          kind="main"
          busy={checking && 'Checking…'}
          disabled={busy && next.go === review && !checking}
          onClick={next.go}
        >
          {next.label}
        </Button>
      )}
      {!next && default_budget && <p>{rupees(default_budget)} budget</p>}
      <Dialog open={open} onClose={onClose} label="Your bill" className="sheet">
        {/* Only while it is open, so that it starts afresh each time. */}
        {open && (
          <div ref={sheet} className="paper">
            <Bill
              {...bill}
              following={{
                ...following,
                dismiss() {
                  following.dismiss()
                  onClose()
                },
              }}
            />
            <IconButton label="Close" icon="cross" className="close" onClick={onClose} />
          </div>
        )}
      </Dialog>
    </section>
  )
}
