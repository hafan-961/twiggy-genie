// The conversation, and the box to say something in.
import { useCallback, useEffect, useRef } from 'react'
import type { CartItem, Dish, DishList, Message, Profile } from '../types.ts'
import type { ChatControl } from '../useChat.ts'
import { useWide } from '../useWide.ts'
import { clock, news } from '../words.ts'
import Composer from './Composer.tsx'
import Reply from './Reply.tsx'
import { useScrolling } from './useScrolling.ts'
import Welcome, { Ideas } from './Welcome.tsx'

export type ChatProps = {
  chat: ChatControl
  /** What is on the bill now. */
  items: CartItem[]
  /** Where that is from. Empty if the bill is. */
  restaurant: string
  profile: Profile
  hasOrdered: boolean
  /** Puts a dish on the bill. Throws an ApiError if the server refuses, with the code
   * DIFFERENT_RESTAURANT unless `replace` is set. */
  onAdd: (dish: Dish, list: DishList, replace: boolean) => Promise<void>
  /** Sets the new number of a dish that is on the bill. 0 removes it. Throws like onAdd. */
  onQuantity: (dishId: string, quantity: number) => Promise<void>
}

const GREETING = 'What do you feel like eating?'
const touch = window.matchMedia('(pointer: coarse)')

export default function Chat({ chat, profile, hasOrdered, ...cart }: ChatProps) {
  const { messages, busy } = chat
  const wide = useWide()
  const empty = messages.length === 0
  const lastReply = messages.findLast((message) => message.role === 'genie')
  const area = useScrolling(messages, busy)
  const box = useRef<HTMLTextAreaElement>(null)

  /** For when the button you used is gone. On a phone the message box would open the keyboard,
   * which hides half of the answer. */
  const takeFocus = useCallback(() => {
    const next = touch.matches ? area : box
    next.current?.focus({ preventScroll: true })
  }, [area])
  // At the start, and after "New chat"
  useEffect(() => {
    if (empty) takeFocus()
  }, [empty, takeFocus])

  function say(text: string, how = { spoken: false }) {
    chat.send(text, how)
    takeFocus()
  }

  const ideas = empty && <Ideas profile={profile} hasOrdered={hasOrdered} onTap={say} />
  return (
    <main className={`chat ${empty ? 'empty' : ''}`}>
      <div
        ref={area}
        className="scroll"
        role="region"
        aria-label="Conversation"
        tabIndex={empty ? -1 : 0}
      >
        {/* This element stays, so that its size can be watched. */}
        <div className="page">
          {empty ? (
            <Welcome greeting={GREETING} />
          ) : (
            <>
              <h2 className="opening">{GREETING}</h2>
              <div className="lane">
                {messages.map((message, index) => {
                  if (message.role === 'user') return <Said key={index} text={message.text} />
                  if (message.role === 'order') return <Updates key={index} {...message} />
                  return (
                    <Reply
                      key={index}
                      message={message}
                      last={message === lastReply}
                      chat={chat}
                      onSay={say}
                      onRetry={() => {
                        chat.retry()
                        takeFocus()
                      }}
                      {...cart}
                    />
                  )
                })}
              </div>
            </>
          )}
          {!wide && ideas}
        </div>
      </div>
      <Composer
        box={box}
        busy={busy}
        empty={empty}
        speaking={chat.speaking}
        onHush={chat.hush}
        onSend={say}
      />
      {wide && ideas}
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
function Updates({ id, restaurant, steps }: Extract<Message, { role: 'order' }>) {
  return (
    <div className="updates">
      {steps.map(({ status, at }) => (
        <p key={status}>
          {news(status, restaurant, id)} <time dateTime={at}>{clock(at)}</time>
        </p>
      ))}
    </div>
  )
}
