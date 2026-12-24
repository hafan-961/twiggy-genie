// The ordering screen: the chat, and the bill next to it. On a phone the bill is a bar at the
// bottom that opens.
import { useEffect, useRef, useState } from 'react'
import { ApiError, problemOf } from './api.ts'
import Bill, { type BillProps } from './bill/Bill.tsx'
import BillBar from './bill/BillBar.tsx'
import Chat from './chat/Chat.tsx'
import Header from './Header.tsx'
import { Button, Dialog, Notice } from './parts.tsx'
import { asLabelled } from './start/food.ts'
import ProfilePanel, { type ProfileField } from './start/ProfilePanel.tsx'
import type { CartChange, Dish, DishList, Problem, Profile } from './types.ts'
import { NO_LIMIT, useCart } from './useCart.ts'
import { forgetChat, useChat } from './useChat.ts'
import { useOrder } from './useOrder.ts'
import { useWide } from './useWide.ts'
import { news } from './words.ts'

type Props = {
  profile: Profile
  onSaved: (profile: Profile) => void
  onLogOut: () => void
}

export default function Ordering({ profile, onSaved, onLogOut }: Props) {
  const wide = useWide()
  const cart = useCart()
  const following = useOrder()
  const [billOpen, setBillOpen] = useState(false) // on a phone
  const [hidden, setHidden] = useState(false) // the bill next to the chat, closed with its cross
  const [editing, setEditing] = useState<ProfileField | null>(null)

  // A change the limit stopped: why, and the same change to make if they say so.
  const [over, setOver] = useState<(Problem & { anyway: CartChange }) | null>(null)

  const chat = useChat({
    user: profile.email,
    onCart: cart.reload,
    onOrder: following.follow,
    onDone({ quiet, waiting, ordered, failed }) {
      if (waiting) {
        setBillOpen(true) // Genie needs a yes
        setHidden(false)
      }
      if (!waiting && quiet && !ordered) setBillOpen(false) // the chat says why not
      if (failed) following.find() // the order may have been placed all the same
    },
  })

  // The chat tells each new step of an order, and so does a screen reader.
  const { order } = following
  const { hear } = chat
  const [update, setUpdate] = useState('')
  const told = useRef('')
  useEffect(() => {
    if (!order) return
    hear(order)
    const step = `${order.order_id} ${order.status}`
    if (told.current.startsWith(`${order.order_id} `) && told.current !== step) {
      setUpdate(news(order.status, order.restaurant_name, order.order_id))
    }
    told.current = step
  }, [order, hear])

  // Another assistant may have changed something meanwhile.
  const { reload } = cart
  const { find } = following
  useEffect(() => {
    const look = () => {
      if (document.visibilityState !== 'visible') return
      reload()
      find()
    }
    document.addEventListener('visibilitychange', look)
    return () => document.removeEventListener('visibilitychange', look)
  }, [reload, find])

  const ignored = cart.view?.limits.ignored

  // The limit's refusal is a pop-up, so that it is seen wherever the page has scrolled to.
  async function change(body: CartChange) {
    chat.cartChanged()
    try {
      await cart.change(body)
    } catch (error) {
      if (!(error instanceof ApiError && error.code === 'LIMIT_EXCEEDED')) throw error
      setOver({ ...problemOf(error), anyway: { ...body, max_total: NO_LIMIT } })
    }
  }
  const add = (dish: Dish, list: DishList, replace: boolean) =>
    change({
      dish_id: dish.id,
      quantity: list.quantity,
      replace_cart: replace,
      exclude_allergens: list.exclude_allergens,
      // A list from "under ₹200" must not bring back a limit they chose to ignore.
      max_total: ignored ? undefined : list.max_total,
    })
  function ignoreLimit(body: CartChange) {
    setOver(null)
    // Anything else it now runs into is shown by the cart, as the server has it.
    change(body).catch(cart.reload)
  }

  const saved = (changed: Profile) => {
    onSaved(changed)
    chat.cartChanged() // the order was checked against the old profile
    return cart.reload()
  }

  const items = cart.view?.items ?? []
  const limit = cart.view?.limits.max_total
  const overLimit = !!limit && !!cart.view && cart.view.total > limit
  const bill: BillProps = {
    cart: cart.view,
    problem: cart.problem,
    onReload: cart.reload,
    onQuantity: (dish_id, quantity) => change({ dish_id, quantity }),
    waiting: chat.waiting,
    busy: chat.busy,
    settling: chat.settling,
    // The same words as in the chat, and so the same checks: preview_order, then a yes.
    onReview: () => chat.send(overLimit || ignored ? 'checkout, no limit' : 'checkout', { quiet: true }),
    onConfirm: () => chat.send('yes', { quiet: true }),
    onCancel: () => chat.send('no', { quiet: true }),
    following,
    onEdit: setEditing,
  }
  const dishes = items.reduce((sum, item) => sum + item.quantity, 0)

  function showBill() {
    setHidden(false)
    // The button you used is gone, so go on from the heading of the bill.
    requestAnimationFrame(() => document.querySelector<HTMLElement>('.side h2')?.focus())
  }

  return (
    <div className={`app ${hidden ? 'alone' : ''}`}>
      <div className="talk">
        <Header
          profile={profile}
          avoid={[
            ...new Set([
              ...profile.allergens,
              ...[...(cart.view?.limits.allergens ?? []), ...chat.avoid].map(asLabelled),
            ]),
          ]}
          canStartOver={chat.messages.length > 0}
          onStartOver={chat.startOver}
          onProfile={() => setEditing('diet')}
          onSaved={saved}
          cart={wide && hidden ? { dishes, total: cart.view?.total ?? 0, onShow: showBill } : null}
        />
        <Chat
          chat={chat}
          items={items}
          restaurant={cart.view?.restaurant_name ?? ''}
          profile={profile}
          hasOrdered={following.hasOrdered}
          onAdd={add}
          onQuantity={bill.onQuantity}
        />
      </div>
      {wide && !hidden && (
        <aside className="side" aria-label="Your bill">
          <Bill {...bill} onHide={() => setHidden(true)} />
        </aside>
      )}
      {!wide && (
        <BillBar
          {...bill}
          open={billOpen}
          onOpen={() => setBillOpen(true)}
          onClose={() => setBillOpen(false)}
        />
      )}
      <Dialog
        open={over !== null}
        onClose={() => setOver(null)}
        label="Maximum order limit exceeded"
        className="limit"
      >
        {over && (
          <Notice title={over.title} text={over.text}>
            <Button onClick={() => ignoreLimit(over.anyway)}>Ignore limit this time</Button>
            <Button kind="quiet" onClick={() => setOver(null)}>
              Keep my limit
            </Button>
          </Notice>
        )}
      </Dialog>
      <ProfilePanel
        profile={profile}
        field={editing}
        onClose={() => setEditing(null)}
        onSaved={saved}
        onLogOut={() => {
          forgetChat()
          onLogOut()
        }}
      />
      <p className="sr-only" role="status">
        {chat.announcement}
      </p>
      <p className="sr-only" role="status">
        {update}
      </p>
    </div>
  )
}
