// The ordering screen: the chat or a page to browse, and next to it the bill, once there is one. On
// a phone the bill is a bar at the bottom that opens.
import { useEffect, useRef, useState } from 'react'
import { api, ApiError, problemOf } from './api.ts'
import Bill, { type BillProps } from './bill/Bill.tsx'
import BillBar from './bill/BillBar.tsx'
import MoreFrom from './bill/MoreFrom.tsx'
import Chat from './chat/Chat.tsx'
import type { Said, Shop } from './food/Buy.tsx'
import { NOTHING_CHOSEN } from './food/choose.ts'
import DishesPage from './food/DishesPage.tsx'
import DishPage from './food/DishPage.tsx'
import { RestaurantPage, RestaurantsPage } from './food/RestaurantsPage.tsx'
import Header from './Header.tsx'
import { Button, Dialog, Notice } from './parts.tsx'
import { ruleName, takenBack, type ChatRule } from './start/chatRules.ts'
import { asLabelled } from './start/food.ts'
import ProfilePanel, { type ProfileField } from './start/ProfilePanel.tsx'
import type { CartChange, Dish, Order, Problem, Profile } from './types.ts'
import { NO_LIMIT, useCart } from './useCart.ts'
import { forgetChat, useChat } from './useChat.ts'
import { useDishes } from './useDishes.ts'
import { useOrder } from './useOrder.ts'
import { goToGenie, useRoute } from './useRoute.ts'
import { useWide } from './useWide.ts'
import { inWords, news, placesOf, rupees } from './words.ts'

type Props = {
  profile: Profile
  onSaved: (profile: Profile) => void
  onLogOut: () => void
}

const focus = (what: string) =>
  requestAnimationFrame(() => document.querySelector<HTMLElement>(what)?.focus())

/** A question or a problem on top of the page, so that it is seen wherever that has scrolled to. */
const LOOK_MS = 10_000
const WATCHED_MS = 3 * 60_000

type Popup = Problem & { yes?: { label: string; go: () => void }; no: string }

export default function Ordering({ profile, onSaved, onLogOut }: Props) {
  const wide = useWide()
  const cart = useCart()
  const following = useOrder()
  const [billOpen, setBillOpen] = useState(false) // on a phone
  const [editing, setEditing] = useState<ProfileField | null>(null)
  const [popup, setPopup] = useState<Popup | null>(null)
  const [browsing, setBrowsing] = useState(NOTHING_CHOSEN)
  const [page, ...rest] = useRoute()

  const chat = useChat({
    user: profile.id, // not the email: some have none, and they must not share a chat
    onCart: cart.reload,
    // If that fails, the server goes by the new one all the same.
    onProfile: () => void api<Profile>('/profile').then(onSaved, () => {}),
    onOrder: following.follow,
    onDone({ quiet, waiting, ordered, failed }) {
      if (waiting) {
        setBillOpen(true) // Genie needs a yes
        setPanel('open')
      }
      if (!waiting && quiet && !ordered) {
        setBillOpen(false) // the chat says why not
        goToGenie()
      }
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
      setUpdate(news(order.status, inWords(placesOf(order.items), 'and'), order.order_id))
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

  // Or changes it while this page is open, next to it. Not when nobody has touched the page for a
  // while: each look keeps the database awake.
  const { busy } = chat
  useEffect(() => {
    let touched = Date.now()
    const onTouch = () => (touched = Date.now())
    const events = ['pointermove', 'pointerdown', 'keydown', 'focus'] as const
    for (const name of events) window.addEventListener(name, onTouch, { passive: true })
    const timer = setInterval(() => {
      const there = document.visibilityState === 'visible' && Date.now() - touched < WATCHED_MS
      if (there && !busy) reload()
    }, LOOK_MS)
    return () => {
      clearInterval(timer)
      for (const name of events) window.removeEventListener(name, onTouch)
    }
  }, [reload, busy])

  const items = cart.view?.items ?? []
  const avoid = [
    ...new Set([
      ...profile.allergens,
      ...[...(cart.view?.limits.allergens ?? []), ...chat.avoid].map(asLabelled),
    ]),
  ]
  const rules = [profile.diet, profile.city, profile.lat, profile.lng].join()
  const food = useDishes(avoid, rules)

  // The bill next to the page opens by itself for the first dish, and closes when there is nothing
  // left on it. Until then it stays as you put it.
  const [panel, setPanel] = useState<'auto' | 'open' | 'closed'>('auto')
  const inUse = items.length > 0 || following.id !== null || cart.problem !== ''
  const [wasInUse, setWasInUse] = useState(inUse)
  if (wasInUse !== inUse) {
    setWasInUse(inUse)
    setPanel('auto')
  }
  // The button that took the last dish off is gone with the bill.
  useEffect(() => {
    if (!inUse && document.activeElement === document.body) focus('.show-cart')
  }, [inUse])
  const showsBill = wide && (panel === 'auto' ? inUse : panel === 'open')

  const ignored = cart.view?.limits.ignored

  // The limit's refusal is a pop-up. It has a way on, so it is no error.
  async function change(body: CartChange) {
    chat.cartChanged()
    try {
      await cart.change(body)
    } catch (error) {
      if (!(error instanceof ApiError && error.code === 'LIMIT_EXCEEDED')) throw error
      setPopup({
        ...problemOf(error),
        yes: {
          label: 'Ignore limit this time',
          // Anything else it now runs into is shown by the cart, as the server has it.
          go: () => change({ ...body, max_total: NO_LIMIT }).catch(cart.reload),
        },
        no: 'Keep my limit',
      })
    }
  }
  const [adding, setAdding] = useState('')
  async function add(dish: Dish, said?: Said) {
    setAdding(dish.id)
    try {
      await change({
        dish_id: dish.id,
        quantity: said?.quantity ?? 1,
        exclude_allergens: chat.avoid, // not the list's: they may have taken one back since
        // A list from "under ₹200" must not bring back a limit they chose to ignore.
        max_total: ignored ? undefined : said?.max_total,
      })
    } catch (error) {
      setPopup({ ...problemOf(error), no: 'Close' })
    }
    setAdding('')
  }

  /** An earlier order, into the cart. Nothing is ordered before a yes, and the server checks each
   * dish: a place may be closed, or a dish no longer suit them. */
  async function orderAgain(items: Order['items'], max_total?: number) {
    setEditing(null)
    chat.cartChanged()
    const refused: Problem[] = []
    for (const [index, { dish_id, quantity }] of items.entries()) {
      try {
        const has = cart.view?.items.find((item) => item.dish_id === dish_id)?.quantity ?? 0
        const many = Math.max(quantity, has)
        await cart.change({ dish_id, quantity: many, exclude_allergens: chat.avoid, max_total })
      } catch (error) {
        if (error instanceof ApiError && error.code === 'LIMIT_EXCEEDED') {
          setPopup({
            ...problemOf(error),
            yes: {
              label: 'Ignore limit this time',
              go: () => orderAgain(items.slice(index), NO_LIMIT),
            },
            no: 'Keep my limit',
          })
          return
        }
        refused.push(problemOf(error))
      }
    }
    const [first] = refused
    if (first) setPopup({ ...first, text: refused.map(({ text }) => text).join(' '), no: 'Close' })
    if (refused.length < items.length) {
      setBillOpen(true)
      setPanel('open')
    }
  }
  const shop: Shop = {
    items,
    locked: chat.settling,
    adding,
    add,
    change: (dish_id, quantity) =>
      void change({ dish_id, quantity }).catch((error) =>
        setPopup({ ...problemOf(error), no: 'Close' }),
      ),
  }

  const saved = (changed: Profile) => {
    onSaved(changed)
    chat.cartChanged() // the order was checked against the old profile
    return cart.reload()
  }

  /** Over the limit is only for an order without one, so what went past it comes out. */
  async function turnLimitOn() {
    const after = await cart.restoreLimit()
    if (!after) return
    const left = new Map(after.items.map((item) => [item.dish_id, item.quantity]))
    const out = items
      .map((item) => ({ name: item.name, many: item.quantity - (left.get(item.dish_id) ?? 0) }))
      .filter(({ many }) => many > 0)
      .map(({ name, many }) => `${many} × ${name}`)
    if (!out.length) return
    setPopup({
      title: `Your ${rupees(after.limits.default_budget ?? 0)} limit is back on`,
      text: `I took out ${inWords(out, 'and')}, so that your cart fits it.`,
      no: 'Okay',
    })
  }

  // Only said in the chat. What is in the profile is changed there.
  const inChat: ChatRule[] = avoid
    .filter((id) => !profile.allergens.includes(id))
    .map((allergen) => ({ allergen }))
  if (chat.diet && chat.diet !== profile.diet && profile.diet !== 'jain') {
    inChat.unshift({ diet: chat.diet })
  }
  const stopInChat = (rule: ChatRule) => void chat.send(takenBack(rule))

  const limit = cart.view?.limits.max_total
  const overLimit = !!limit && !!cart.view && cart.view.total > limit
  const bill: BillProps = {
    cart: cart.view,
    problem: cart.problem,
    onReload: cart.reload,
    onQuantity: (dish_id, quantity) => change({ dish_id, quantity }),
    onRestoreLimit: () => {
      chat.cartChanged()
      void turnLimitOn()
    },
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
  // The button you used is gone after either, so go on from the other side.
  function showBill() {
    setPanel('open')
    focus('.side h2')
  }
  function hideBill() {
    setPanel('closed')
    focus('.show-cart')
  }

  const said = chat.messages.length > 0
  return (
    <div className={`app ${showsBill ? 'with' : ''} ${chat.waiting ? 'paying' : ''}`}>
      <div className="talk">
        <Header
          page={page}
          profile={profile}
          avoid={avoid}
          chatDiet={chat.diet}
          busy={chat.busy}
          onStopInChat={stopInChat}
          chatting={said}
          onStartOver={() => {
            chat.startOver()
            // "Under ₹150" was said in the old chat, so it goes with it. An ignored limit stays off.
            if (cart.view?.limits.max_total) cart.restoreLimit()
            if (inChat.length) cart.allowAgain() // "no dairy" was for that chat, too
          }}
          onProfile={() => setEditing('diet')}
          onSaved={saved}
          cart={
            wide && !showsBill
              ? {
                  label: items.length
                    ? `Cart, ${rupees(cart.view?.total ?? 0)}`
                    : following.id === null
                      ? 'Cart'
                      : 'Your order',
                  onShow: showBill,
                }
              : null
          }
        />
        <Chat
          chat={chat}
          shop={shop}
          food={food}
          profile={profile}
          hasOrdered={following.hasOrdered}
          usual={following.usual}
          home={page === 'home'}
          hidden={['dishes', 'dish', 'restaurants'].includes(page)}
        />
        {page === 'dishes' && !rest[0] && (
          <DishesPage food={food} shop={shop} browsing={browsing} onBrowse={setBrowsing} />
        )}
        {page === 'dishes' && rest[0] && (
          <DishPage key={rest.join()} food={food} shop={shop} kind={rest[0]} by={rest[1]} />
        )}
        {page === 'dish' && <DishPage key={rest[0]} food={food} shop={shop} id={rest[0]} />}
        {page === 'restaurants' && !rest[0] && <RestaurantsPage avoid={avoid} rules={rules} />}
        {page === 'restaurants' && rest[0] && (
          <RestaurantPage key={rest[0]} id={rest[0]} food={food} shop={shop} />
        )}
      </div>
      {showsBill && (
        <aside className="side" aria-label="Your bill">
          <Bill
            {...bill}
            onHide={hideBill}
            below={cart.view && <MoreFrom cart={cart.view} known={food.dishes ?? []} shop={shop} />}
          />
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
        open={popup !== null}
        onClose={() => setPopup(null)}
        label={popup?.title ?? ''}
        className="limit"
      >
        {popup && (
          <Notice title={popup.title} text={popup.text}>
            {popup.yes && (
              <Button
                onClick={() => {
                  setPopup(null)
                  popup.yes?.go()
                }}
              >
                {popup.yes.label}
              </Button>
            )}
            <Button kind="quiet" onClick={() => setPopup(null)}>
              {popup.no}
            </Button>
          </Notice>
        )}
      </Dialog>
      <ProfilePanel
        profile={profile}
        field={editing}
        inChat={inChat.map((rule) => ({
          name: ruleName(rule),
          stop: () => {
            setEditing(null)
            stopInChat(rule)
          },
        }))}
        busy={chat.busy}
        onClose={() => setEditing(null)}
        onSaved={saved}
        onAgain={(order) => void orderAgain(order.items)}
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
