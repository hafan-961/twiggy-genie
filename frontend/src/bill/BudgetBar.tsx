import { Button } from '../parts.tsx'
import type { CartView } from '../types.ts'
import { rupees } from '../words.ts'

/** How far the money goes. What they asked for in the chat counts before the usual budget. */
type Props = { cart: CartView; onSet: () => void; onRestore: () => void }

export default function BudgetBar({ cart, onSet, onRestore }: Props) {
  const { total } = cart
  const { max_total, default_budget } = cart.limits
  if (cart.limits.ignored) {
    // They chose to go past it, so there is nothing to measure against. But say so.
    if (!default_budget) return null
    return (
      <div className="budget">
        <p>Your {rupees(default_budget)} limit is off for this order.</p>
        <Button kind="quiet" className="set" onClick={onRestore}>
          Turn it back on
        </Button>
      </div>
    )
  }
  // The lower of the two, as the server has it: "under ₹200" doesn't raise a ₹100 budget.
  const asked = max_total && (!default_budget || max_total < default_budget) ? max_total : null
  const limit = asked ?? default_budget
  if (!limit) {
    return (
      <Button kind="quiet" className="set" onClick={onSet}>
        Set a budget
      </Button>
    )
  }
  const which = asked ? `the ${rupees(limit)} you asked for` : `your ${rupees(limit)} budget`
  const over = total - limit
  const most = Math.max(total, limit)
  return (
    <div className="budget">
      <div className="bar" aria-hidden="true">
        <i style={{ width: `${(Math.min(total, limit) / most) * 100}%` }} />
        {over > 0 && <i style={{ width: `${Math.max(6, (over / most) * 100)}%` }} />}
      </div>
      <p>
        {over > 0 && (
          <>
            <b>{rupees(over)} over</b> {which}
          </>
        )}
        {over < 0 && (
          <>
            <b>{rupees(-over)} left</b> of {which}
          </>
        )}
        {over === 0 && `Exactly ${which}`}
      </p>
    </div>
  )
}
