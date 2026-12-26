// The conversation with Genie: sends messages, reads the stream, and keeps the chat over a reload.
import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, chat, problemOf } from './api.ts'
import type { ChatEvent, GenieMessage, Message, Order, Part, Waiting } from './types.ts'
import { speak, stopSpeaking } from './voice.ts'
import { inWords, placesOf, pretty } from './words.ts'

type State = {
  messages: Message[]
  conversation: string | null
  waiting: Waiting
  yesOrNo: boolean // Genie asked something that a yes or no answers
  avoid: string[] // allergies said in this chat
  told: Record<number, number> // how many steps of each order the chat has told about
}
const NOTHING: State = {
  messages: [],
  conversation: null,
  waiting: null,
  yesOrNo: false,
  avoid: [],
  told: {},
}

const KEY = 'twiggy-chat'

/** The chat of this browser tab, if it is this person's. */
function load(user: number): State {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) ?? '')
    if (saved.user !== user) return NOTHING
    const state: State = { ...NOTHING, ...saved.state }
    const last = state.messages[state.messages.length - 1]
    if (last?.role === 'genie' && !last.parts.length && !last.problem) {
      const title = 'The page was reloaded before Genie answered'
      const text = 'Check your cart: it may have changed already. Then ask again.'
      state.messages[state.messages.length - 1] = { ...last, problem: { title, text, again: '' } }
    }
    return state
  } catch {
    return NOTHING
  }
}

export function forgetChat() {
  try {
    sessionStorage.removeItem(KEY)
  } catch {
    // Some browsers refuse storage. Then there is nothing to forget either.
  }
}

/** What an order preview says besides the items, the total and "Reply yes": "That's longer than
 * the 30 minutes you asked for." The rest is on the bill. */
const notesOf = (preview: string) =>
  preview
    .split('\n')
    .slice(1, -1)
    .filter((line) => line && !line.startsWith('Allergen information is'))

/** "There's no dessert here. Your order so far:" is followed by the bill, not by a list. */
const withoutLeadIn = (part: Part): Part =>
  part.kind === 'text' ? { ...part, text: part.text.replace(/ Your order so far:$/, '') } : part

/** A reply as a screen reader says it. */
function aloud(message: GenieMessage) {
  return message.parts
    .map((part) => {
      if (part.kind === 'text') return part.text
      if (part.kind === 'bill') return ['Your bill is ready to confirm.', ...part.notes].join(' ')
      if (part.kind === 'restaurants') {
        const names = part.list.restaurants.map((r) => `${r.name}, rated ${r.rating}`)
        return `${part.list.heading} ${names.join('. ')}.`
      }
      const dishes = part.list.dishes.map((dish) => `${dish.name}, ${dish.price} rupees`)
      return [part.list.heading, `${dishes.join('. ')}.`, part.list.ending].join(' ')
    })
    .map(pretty)
    .join(' ')
}

type Options = {
  user: number
  /** The cart may have changed. Done when the new one is here. */
  onCart: () => Promise<void>
  /** The profile may have changed: they said that they can't have something. */
  onProfile: () => void
  /** Genie placed, tracked or cancelled this order. */
  onOrder: (id: number) => void
  /** A turn ended. `quiet`: it came from a button on the bill. */
  onDone: (turn: { quiet: boolean; waiting: Waiting; ordered: boolean; failed: boolean }) => void
}

export type ChatControl = {
  messages: Message[]
  waiting: Waiting
  yesOrNo: boolean
  avoid: string[]
  busy: boolean
  /** The running turn is about the order on the bill, so the cart must hold still. */
  settling: boolean
  /** For screen readers. */
  announcement: string
  /** Genie is reading a reply aloud. */
  speaking: boolean
  /** Stops reading aloud. */
  hush: () => void
  /** `quiet`: a button on the bill, so it needs no bubble. `spoken`: read the reply aloud. */
  send: (text: string, how?: { quiet?: boolean; spoken?: boolean }) => Promise<void>
  /** Sends the last message again, in place of the reply that failed. */
  retry: () => void
  startOver: () => void
  /** The cart was changed by hand, so what the bill waited for no longer holds. */
  cartChanged: () => void
  /** News about an order. The chat tells the steps it hasn't told yet. */
  hear: (order: Order) => void
}

export function useChat({ user, onCart, onProfile, onOrder, onDone }: Options): ChatControl {
  const [state, setState] = useState(() => load(user))
  const [busy, setBusy] = useState(false)
  const [settling, setSettling] = useState(false)
  const [announcement, setAnnouncement] = useState('')
  const [speaking, setSpeaking] = useState(false) // stopSpeaking() sets it back, through onEnd
  const turn = useRef(0) // so that a reply to a chat that was thrown away is ignored

  useEffect(() => {
    try {
      sessionStorage.setItem(KEY, JSON.stringify({ user, state }))
    } catch {
      // Then the chat just doesn't survive a reload.
    }
  }, [user, state])

  useEffect(() => stopSpeaking, [])

  /** One turn. `before`: the chat above the reply. */
  async function run(
    text: string,
    { quiet = false, spoken = false },
    before: (messages: Message[]) => Message[],
  ) {
    const mine = ++turn.current
    const set: typeof setState = (next) => {
      if (mine === turn.current) setState(next)
    }
    // The reply being written. Order updates may arrive after it, so it isn't always the last.
    let reply: GenieMessage = { role: 'genie', parts: [], tools: [] }
    const show = (more: Partial<GenieMessage>) => {
      const [old, changed] = [reply, { ...reply, ...more }]
      reply = changed
      set((s) => ({ ...s, messages: s.messages.map((m) => (m === old ? changed : m)) }))
    }

    stopSpeaking()
    setBusy(true)
    const answering = quiet || state.waiting !== null
    setSettling(answering)
    setAnnouncement('')
    const empty = reply
    set((s) => ({ ...s, yesOrNo: false, messages: [...before(s.messages), empty] }))

    let words = '' // the whole reply as text, to read aloud
    let next: 'list' | 'bill' | null = null // what the next text says again
    let waiting: Waiting = null
    let yesOrNo = false
    let previewed = false
    let ordered = false
    let failure: unknown = null

    function onEvent(event: ChatEvent) {
      if (event.type === 'start') set((s) => ({ ...s, conversation: event.conversation_id }))
      if (event.type === 'tool') {
        const others = reply.tools.filter((tool) => tool.id !== event.id)
        show({ tools: [...others, event].sort((a, b) => a.id - b.id) })
        if (event.name === 'preview_order' && event.status === 'done') {
          previewed = true
          next = 'bill'
        }
      }
      if (event.type === 'dishes') {
        const { type: _, ...list } = event
        show({ parts: [...reply.parts, { kind: 'dishes', list }] })
        set((s) => ({ ...s, avoid: list.exclude_allergens }))
        next = 'list'
      }
      if (event.type === 'restaurants') {
        const { type: _, ...list } = event
        show({ parts: [...reply.parts, { kind: 'restaurants', list }] })
        next = 'list'
      }
      if (event.type === 'token') {
        words += event.text
        const said = event.text.trim()
        if (next === 'bill') {
          const parts = reply.parts.map(withoutLeadIn)
          show({ parts: [...parts, { kind: 'bill', notes: notesOf(said) }] })
        }
        if (next === null) show({ parts: [...reply.parts, { kind: 'text', text: said }] })
        next = null
      }
      // An answer to the bill changes the cart and the question. They wait for each other.
      if (event.type === 'cart' && !answering) onCart()
      if (event.type === 'memory') onProfile()
      if (event.type === 'order') {
        ordered = true
        show({ order: event.order_id })
        // The status it has now is in the reply already. Only what comes later is news.
        set((s) => ({ ...s, told: { ...s.told, [event.order_id]: 0 } }))
        onOrder(event.order_id)
      }
      if (event.type === 'done') {
        if (event.awaiting_confirmation) waiting = previewed ? 'yes' : 'second yes'
        yesOrNo = event.yes_or_no
        const asked = Object.entries(event.usage).map(([model, { calls }]) => [model, calls])
        show({ ai: Object.fromEntries(asked) })
      }
      if (event.type === 'error') failure = new ApiError(event.code, event.message)
    }

    await chat({ message: text, conversation_id: state.conversation }, onEvent).catch((error) => {
      failure = error
    })
    await onCart()
    if (mine !== turn.current) return
    if (failure) {
      const problem = problemOf(failure)
      // The line may have dropped after Genie changed something.
      if (failure instanceof TypeError) {
        problem.text = 'Check your internet and your cart, then try again.'
      }
      show({ problem: { ...problem, again: text } })
    }
    setState((s) => ({ ...s, waiting, yesOrNo }))
    setBusy(false)
    setSettling(false)
    setAnnouncement(reply.problem ? `${reply.problem.title}. ${reply.problem.text}` : aloud(reply))
    if (spoken && words) {
      setSpeaking(true)
      speak(words, () => setSpeaking(false))
    }
    onDone({ quiet, waiting, ordered, failed: failure !== null })
  }

  async function send(said: string, how: { quiet?: boolean; spoken?: boolean } = {}) {
    const text = said.trim()
    if (!text || busy) return
    await run(text, how, (all) => (how.quiet ? all : [...all, { role: 'user', text }]))
  }

  function retry() {
    const failed = state.messages.findLast((m) => m.role === 'genie' && m.problem?.again)
    if (busy || failed?.role !== 'genie') return
    run(failed.problem!.again, {}, (all) => all.filter((m) => m !== failed))
  }

  function startOver() {
    turn.current++
    stopSpeaking()
    setState(NOTHING)
    setBusy(false)
    setSettling(false)
    setAnnouncement('New chat')
  }

  const cartChanged = useCallback(() => {
    setState((s) => (s.waiting ? { ...s, waiting: null } : s))
  }, [])

  const hear = useCallback((order: Order) => {
    setState((s) => {
      const known = s.told[order.order_id]
      if (known === undefined) return s // this chat has nothing to do with that order
      const told = { ...s.told, [order.order_id]: order.timeline.length }
      const steps = order.timeline.slice(known)
      if (known === 0 || steps.length === 0) return { ...s, told }
      const last = s.messages[s.messages.length - 1]
      const together = last?.role === 'order' && last.id === order.order_id
      const messages: Message[] = together
        ? [...s.messages.slice(0, -1), { ...last, steps: [...last.steps, ...steps] }]
        : [
            ...s.messages,
            {
              role: 'order',
              id: order.order_id,
              restaurant: inWords(placesOf(order.items), 'and'),
              steps,
            },
          ]
      return { ...s, told, messages }
    })
  }, [])

  return {
    messages: state.messages,
    waiting: state.waiting,
    yesOrNo: state.yesOrNo,
    avoid: state.avoid,
    busy,
    settling,
    announcement,
    speaking,
    hush: stopSpeaking,
    send,
    retry,
    startOver,
    cartChanged,
    hear,
  }
}
