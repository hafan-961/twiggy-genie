import { Button } from '../parts.tsx'
import type { CartView } from '../types.ts'
import { rupees } from '../words.ts'

/** How far the money goes. What they asked for in the chat counts before the usual budget. */
export default function BudgetBar({ cart, onSet }: { cart: CartView; onSet: () => void }) {
  const { total } = cart
  const { max_total, default_budget } = cart.limits
  if (cart.limits.ignored) return null // they chose to go past it: nothing to measure against
  const limit = max_total ?? default_budget
  if (!limit) {
    return (
      <Button kind="quiet" className="set" onClick={onSet}>
        Set a budget
      </Button>
    )
  }
  const which = max_total ? `the ${rupees(limit)} you asked for` : `your ${rupees(limit)} budget`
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
