// Where the chat is scrolled to: at its end when something new comes, unless you went up to read.
import { useEffect, useLayoutEffect, useRef } from 'react'
import type { Voiced } from '../talk/spoken.ts'
import type { Message } from '../types.ts'

/** Is the end in sight? `height`: of what you see. A few pixels less still count. */
const atEnd = (area: HTMLElement, height = area.clientHeight) =>
  area.scrollHeight - area.scrollTop - height < 40

/** Returns the ref for the element that scrolls. Its first child holds everything in it. */
export function useScrolling(
  messages: Message[],
  answering: boolean,
  hidden: boolean, // another page is open, or the start screen
  voiced: Voiced | null, // the answer still grows while it is read aloud
) {
  const busy = answering || voiced !== null
  const ref = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const running = useRef(false) // Genie is answering
  const ours = useRef(0) // where we scrolled to, to tell that from what you did
  const place = useRef(0) // where it was. The browser forgets that while another page is open

  const away = useRef(hidden)
  useLayoutEffect(() => {
    away.current = hidden
    if (!hidden) ref.current!.scrollTop = place.current
  }, [hidden])

  // Something new came
  useLayoutEffect(() => {
    const area = ref.current!
    if (busy && !running.current) follow.current = true // you asked, so you want to see it
    running.current = busy
    if (hidden) return
    if (follow.current) {
      const last = area.querySelector<HTMLElement>('.lane > :last-child')
      // An answer that doesn't fit is shown from its start.
      area.scrollTop = Math.min(last ? last.offsetTop - 12 : 0, area.scrollHeight)
      ours.current = area.scrollTop
    }
    if (!busy) follow.current = atEnd(area)
  }, [messages, busy, hidden, voiced])

  // You scrolled or opened something, or the keyboard or the bill took some room
  useEffect(() => {
    const area = ref.current!
    let height = area.clientHeight
    const onScroll = () => {
      if (away.current || !area.clientHeight) return
      place.current = area.scrollTop
      if (Math.abs(area.scrollTop - ours.current) > 1) follow.current = atEnd(area)
    }
    const sizes = new ResizeObserver(() => {
      if (away.current || !area.clientHeight) return
      if (area.clientHeight !== height && atEnd(area, height)) area.scrollTop = area.scrollHeight
      height = area.clientHeight
      if (!running.current) follow.current = atEnd(area)
    })
    area.addEventListener('scroll', onScroll)
    sizes.observe(area)
    sizes.observe(area.firstElementChild!)
    return () => {
      area.removeEventListener('scroll', onScroll)
      sizes.disconnect()
    }
  }, [])

  return ref
}
