// An order on its way, step by step. The server sends each new step by itself.
import { useEffect, useRef, useState } from 'react'
import { ApiError, problemOf } from '../api.ts'
import { Button } from '../parts.tsx'
import type { Order } from '../types.ts'
import { isOver, type OrderControl } from '../useOrder.ts'
import { clock, fromWhere, orderTitle, placesOf, rupees, STEPS } from '../words.ts'

const TOO_LATE = "Too late to cancel: it's already being cooked."

/** The server says how long it still takes at each new step only. This counts on from there, so
 * give it a key: a new step starts it again. */
function TimeLeft({ order }: { order: Order }) {
  const [start] = useState(Date.now)
  const [now, setNow] = useState(start)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 5000)
    return () => clearInterval(timer)
  }, [])
  const seconds = order.seconds_to_delivery - (now - start) / 1000
  let left = 'any moment now'
  if (seconds > 90) left = `in about ${Math.round(seconds / 60)}`
  else if (seconds > 60) left = 'in about a minute'
  else if (seconds > 5) left = 'in less than a minute'
  return (
    <p className="note">
      This demo runs fast. A real order would take about {order.eta_minutes} minutes; yours arrives{' '}
      {left}.
    </p>
  )
}

type CancelProps = { onCancel: () => Promise<void>; onKeep: () => void }

/** Cancelling can't be undone, so it is asked once more. */
function CancelQuestion({ onCancel, onKeep }: CancelProps) {
  const [working, setWorking] = useState(false)
  const [problem, setProblem] = useState('')
  const question = useRef<HTMLParagraphElement>(null)
  useEffect(() => question.current?.focus(), [])

  async function cancel() {
    setWorking(true)
    setProblem('')
    try {
      await onCancel()
    } catch (error) {
      const { title, text } = problemOf(error)
      const late = error instanceof ApiError && error.code === 'NOT_CANCELLABLE'
      setProblem(late ? TOO_LATE : `${title}. ${text}`)
    }
    setWorking(false)
  }

  return (
    <div className="ask">
      <p ref={question} tabIndex={-1}>
        Cancel this order?
      </p>
      <Button busy={working && 'Cancelling…'} onClick={cancel}>
        Cancel order
      </Button>
      <Button kind="quiet" onClick={onKeep}>
        Keep it
      </Button>
      {problem && (
        <p className="why" role="alert">
          {problem}
        </p>
      )}
    </div>
  )
}

type Props = {
  following: OrderControl
  hasCart: boolean // there is a new cart to go back to
}

export default function Tracker({ following, hasCart }: Props) {
  const { id, order, lost, cancel, dismiss } = following
  const [asking, setAsking] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const status = order?.status ?? 'PLACED' // right after "yes" only the number is known
  const reached = order?.timeline ?? []
  const over = order !== null && isOver(order)
  const cancelled = status === 'CANCELLED'
  // A cancelled order has no steps to come.
  const steps = cancelled
    ? [
        ...STEPS.filter((step) => reached.some((each) => each.status === step.status)),
        { status, name: 'Cancelled' },
      ]
    : STEPS
  const now = steps.findIndex((step) => step.status === status)
  const several = order !== null && placesOf(order.items).length > 1

  return (
    <section className="bill">
      <div className="head">
        <h2 ref={heading} tabIndex={-1}>
          {orderTitle(status)}
        </h2>
        <p className="sub">{order && `${fromWhere(order.items)}, ${rupees(order.total)}`}</p>
        <p className="stamp">No. {id}</p>
      </div>
      <ol className="way">
        {steps.map((step, index) => {
          const at = reached.find((each) => each.status === step.status)?.at
          return (
            <li
              key={step.status}
              className={index < now ? 'done' : index === now ? 'now' : 'next'}
              aria-current={index === now ? 'step' : undefined}
            >
              {step.name}
              {at && (
                <time dateTime={at}>
                  {index === now && !over && 'since '}
                  {clock(at)}
                </time>
              )}
            </li>
          )
        })}
      </ol>
      <div className="sum">
        {order && (
          <ul className="got" aria-label="What you ordered">
            {order.items.map(({ dish_id, name, restaurant_name, quantity, price }) => (
              <li key={dish_id}>
                <span>
                  {quantity} × {name}
                  {several && <small>{restaurant_name}</small>}
                </span>
                <b>{rupees(price * quantity)}</b>
              </li>
            ))}
          </ul>
        )}
        {order && !cancelled && (
          <dl className="facts">
            <div>
              <dt>To</dt>
              <dd>{order.address}</dd>
            </div>
          </dl>
        )}
        {over ? (
          <>
            <p className="wish">{cancelled ? 'Nothing will arrive.' : 'Enjoy your meal!'}</p>
            <Button kind="main" onClick={dismiss}>
              {hasCart ? 'Back to your cart' : 'Order something else'}
            </Button>
          </>
        ) : (
          <>
            {lost && <p className="note">Reconnecting… Your order isn't affected.</p>}
            {order && !lost && <TimeLeft key={status} order={order} />}
            {order?.cancellable && !asking && (
              <Button kind="quiet" className="no" onClick={() => setAsking(true)}>
                Cancel order
              </Button>
            )}
            {order?.cancellable && asking && (
              <CancelQuestion
                onCancel={cancel}
                onKeep={() => {
                  setAsking(false)
                  heading.current?.focus()
                }}
              />
            )}
            {/* The kitchen began while they were deciding. */}
            {asking && status === 'PREPARING' && (
              <p className="why" role="alert">
                {TOO_LATE}
              </p>
            )}
          </>
        )}
      </div>
    </section>
  )
}
