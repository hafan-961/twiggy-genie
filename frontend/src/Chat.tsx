import { useEffect, useRef, useState } from 'react'
import { chat, errorText } from './api.ts'
import OrderTracker from './OrderTracker.tsx'
import ToolTrace from './ToolTrace.tsx'
import type { ChatEvent, Message } from './types.ts'

const EXAMPLES = [
  'Something spicy under ₹300 that arrives in 30 minutes',
  'A light dinner for two',
  'Where is my order?',
]

export default function Chat({ onCartChange }: { onCartChange: () => void }) {
  const [messages, setMessages] = useState<Message[]>([])
  const [conversation, setConversation] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [awaiting, setAwaiting] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, awaiting])

  async function send(text: string) {
    if (!text.trim() || busy) return
    setDraft('')
    setBusy(true)
    setAwaiting(false)
    setMessages((all) => [
      ...all,
      { role: 'user', text, tools: [] },
      { role: 'genie', text: '', tools: [] },
    ])
    // Change only the reply being streamed (the last message).
    const update = (change: (message: Message) => Message) =>
      setMessages((all) => [...all.slice(0, -1), change(all[all.length - 1])])

    function onEvent(event: ChatEvent) {
      if (event.type === 'start') setConversation(event.conversation_id)
      if (event.type === 'token') update((m) => ({ ...m, text: m.text + event.text }))
      if (event.type === 'tool') {
        update((m) => {
          const others = m.tools.filter((t) => t.id !== event.id)
          return { ...m, tools: [...others, event].sort((a, b) => a.id - b.id) }
        })
      }
      if (event.type === 'cart') onCartChange()
      if (event.type === 'order') update((m) => ({ ...m, order: event.order_id }))
      if (event.type === 'done') setAwaiting(event.awaiting_confirmation)
      if (event.type === 'error') update((m) => ({ ...m, error: event.message }))
    }

    try {
      await chat({ message: text, conversation_id: conversation }, onEvent)
    } catch (problem) {
      update((m) => ({ ...m, error: errorText(problem) }))
    } finally {
      setBusy(false)
      onCartChange()
    }
  }

  function startOver() {
    setMessages([])
    setConversation(null)
    setAwaiting(false)
  }

  return (
    <section className="card flex h-[75vh] flex-col">
      <div className="flex-1 space-y-4 overflow-y-auto pr-1">
        {messages.length === 0 && (
          <div className="py-8 text-center">
            <p className="text-stone-600">Tell me what you feel like eating.</p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {EXAMPLES.map((example) => (
                <button key={example} className="button-quiet" onClick={() => send(example)}>
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((message, index) =>
          message.role === 'user' ? (
            <p
              key={index}
              className="ml-auto w-fit max-w-[85%] rounded-2xl bg-orange-600 px-4 py-2 whitespace-pre-wrap text-white"
            >
              {message.text}
            </p>
          ) : (
            <div key={index} className="max-w-[90%]">
              <ToolTrace tools={message.tools} />
              {message.text && (
                <p className="w-fit rounded-2xl bg-stone-100 px-4 py-2 whitespace-pre-wrap">
                  {message.text}
                </p>
              )}
              {/* Once per order, under the latest reply about it. */}
              {message.order && index === messages.findLastIndex((m) => m.order === message.order) && (
                <OrderTracker id={message.order} />
              )}
              {message.error && <p className="text-sm text-red-700">{message.error}</p>}
              {busy && index === messages.length - 1 && !message.text && (
                <p className="animate-pulse text-stone-400">Genie is thinking…</p>
              )}
            </div>
          ),
        )}
        {awaiting && (
          <div className="flex gap-2">
            <button className="button" onClick={() => send('Yes')}>
              Yes
            </button>
            <button className="button-quiet" onClick={() => send('No, not yet')}>
              No, not yet
            </button>
          </div>
        )}
        <div ref={bottom} />
      </div>
      <form
        className="mt-3 flex gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          send(draft)
        }}
      >
        <input
          className="input"
          aria-label="Message"
          placeholder="Ask for food…"
          maxLength={1000}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button className="button" disabled={busy || !draft.trim()}>
          Send
        </button>
        {messages.length > 0 && (
          <button type="button" className="button-quiet" disabled={busy} onClick={startOver}>
            New chat
          </button>
        )}
      </form>
    </section>
  )
}
