// The conversation with Genie, and the box to say something in. Before anything is said: one
// question, the box, and a few dishes.
import { useCallback, useEffect, useRef } from 'react'
import type { Shop } from '../food/Buy.tsx'
import Picks from '../food/Picks.tsx'
import type { Language, Message, Order, Profile } from '../types.ts'
import type { ChatControl } from '../useChat.ts'
import type { DishesControl } from '../useDishes.ts'
import { clock, firstName, news } from '../words.ts'
import { useTalk } from '../talk/useTalk.ts'
import Composer from './Composer.tsx'
import Ideas from './Ideas.tsx'
import Question from './Question.tsx'
import Reply from './Reply.tsx'
import { useScrolling } from './useScrolling.ts'

export type ChatProps = {
  chat: ChatControl
  shop: Shop
  food: DishesControl
  profile: Profile
  hasOrdered: boolean
  usual: Order | null
  /** They want the start screen, whatever has been said. */
  home: boolean
  /** Another page is open. The chat stays as it is, with what was being typed. */
  hidden: boolean
}

const touch = window.matchMedia('(pointer: coarse)')

export default function Chat({
  chat,
  shop,
  food,
  profile,
  hasOrdered,
  usual,
  home,
  hidden,
}: ChatProps) {
  const { messages, busy } = chat
  const talk = useTalk(chat)
  const empty = home || messages.length === 0
  const lastReply = messages.findLast((message) => message.role === 'genie')
  const area = useScrolling(messages, busy, hidden || home, chat.voiced)
  const box = useRef<HTMLTextAreaElement>(null)
  const you = firstName(profile.name)

  /** For when the button you used is gone. On a phone the message box would open the keyboard,
   * which hides half of the answer. */
  const takeFocus = useCallback(() => {
    const next = touch.matches ? area : box
    next.current?.focus({ preventScroll: true })
  }, [area])
  // At the start, after "New chat", and back from another page
  useEffect(() => {
    if (!hidden) takeFocus()
  }, [empty, hidden, takeFocus])

  function say(text: string, how = { spoken: false }) {
    chat.send(text, how)
    takeFocus()
  }

  // What Genie put in the cart with each reply, to show it. Not what the chat shows already.
  const shown = new Set<string>()
  const added = messages.map((message) => {
    if (message.role !== 'genie') return []
    const offered = message.parts.flatMap((part) => (part.kind === 'dishes' ? part.list.dishes : []))
    offered.forEach((dish) => shown.add(dish.id))
    const ids = message.tools
      .filter(({ name, status }) => name === 'add_to_cart' && status === 'done')
      .map(({ args }) => String(args.dish_id))
      .filter((id) => !shown.has(id))
    ids.forEach((id) => shown.add(id))
    return (food.dishes ?? []).filter((dish) => ids.includes(dish.id))
  })

  return (
    <main className={`chat ${empty ? 'empty' : ''}`} hidden={hidden}>
      <div
        ref={area}
        className="scroll"
        role="region"
        aria-label="Conversation"
        tabIndex={empty ? -1 : 0}
      >
        {/* This element stays, so that its size can be watched. */}
        <div>
          <h1 className={empty ? 'question' : 'sr-only'}>
            {empty ? <Question key={String(hidden)} name={you} /> : 'Your chat with Genie'}
          </h1>
          {!empty && (
            <div className="lane wide">
              {messages.map((message, index) => {
                if (message.role === 'user') return <Said key={index} text={message.text} />
                if (message.role === 'order') {
                  const before = messages.slice(0, index).findLast((m) => m.role === 'genie')
                  const language = before?.role === 'genie' ? before.language : undefined
                  return <Updates key={index} {...message} language={language} />
                }
                return (
                  <Reply
                    key={index}
                    message={message}
                    added={added[index]}
                    last={message === lastReply}
                    chat={chat}
                    shop={shop}
                    food={food}
                    onSay={say}
                    onRetry={() => {
                      chat.retry()
                      takeFocus()
                    }}
                  />
                )
              })}
            </div>
          )}
        </div>
      </div>
      <Composer
        box={box}
        busy={busy}
        empty={empty}
        speaking={chat.speaking}
        talk={talk}
        onHush={chat.hush}
        onSend={say}
      />
      {empty && (
        <>
          <Ideas profile={profile} hasOrdered={hasOrdered} usual={usual} onTap={say} />
          <div className="wide">
            <Picks food={food} shop={shop} />
          </div>
        </>
      )}
    </main>
  )
}

function Said({ text }: { text: string }) {
  return (
    <p className="me">
      <span className="sr-only">You: </span>
      {text}
    </p>
  )
}

/** An order on its way, live. */
function Updates({
  id,
  restaurant,
  steps,
  language,
}: Extract<Message, { role: 'order' }> & { language?: Language }) {
  return (
    <div className="updates">
      {steps.map(({ status, at }) => (
        <p key={status}>
          {news(status, restaurant, id, language)} <time dateTime={at}>{clock(at)}</time>
        </p>
      ))}
    </div>
  )
}
