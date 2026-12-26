// A choice in the middle of a sentence. It does what the browser's own <select> does, but its list
// looks like the rest of Twiggy. The focus stays on the button, and a screen reader is told which
// option the arrows are at.
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Icon } from '../parts.tsx'

type Props = {
  name: string
  value: number
  choices: { label: string; useful: boolean }[]
  onPick: (choice: number) => void
}

const EDGE = 12 // px to the edge of the page

export default function Pick({ name, value, choices, onPick }: Props) {
  const id = useId()
  const [at, setAt] = useState<number | null>(null) // the option in focus, while the list is open
  const box = useRef<HTMLSpanElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLSpanElement>(null)
  const typed = useRef({ text: '', when: 0 })
  const isOpen = at !== null
  // Which of the choices there are, by their number
  const offered = choices.flatMap(({ useful }, index) =>
    useful || index === 0 || index === value ? [index] : [],
  )

  useEffect(() => {
    if (!isOpen) return
    const onDown = (event: PointerEvent) => {
      if (!box.current!.contains(event.target as Node)) setAt(null)
    }
    document.addEventListener('pointerdown', onDown)
    return () => document.removeEventListener('pointerdown', onDown)
  }, [isOpen])

  // All of the list has to be on the page.
  useLayoutEffect(() => {
    if (!isOpen) return
    const fit = () => {
      const menu = list.current!
      const page = (menu.closest('main') ?? document.documentElement).getBoundingClientRect()
      menu.style.left = '0px'
      menu.style.maxHeight = ''
      const { left, right, top } = menu.getBoundingClientRect()
      const over = Math.max(0, right - (page.right - EDGE))
      menu.style.left = `${-Math.min(over, left - page.left - EDGE)}px`
      menu.style.maxHeight = `${Math.max(150, page.bottom - top - EDGE)}px`
    }
    fit()
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [isOpen])

  useLayoutEffect(() => {
    if (at !== null) document.getElementById(`${id}-${at}`)?.scrollIntoView({ block: 'nearest' })
  }, [id, at])

  function pick(choice: number) {
    setAt(null)
    if (choice !== value) onPick(choice)
  }

  /** To the next option that starts with what was typed. The same letter again goes on from there. */
  function find(letter: string) {
    const now = Date.now()
    const text = (now - typed.current.when < 700 ? typed.current.text : '') + letter.toLowerCase()
    typed.current = { text, when: now }
    const same = [...text].every((each) => each === text[0])
    const wanted = same ? text[0] : text
    const from = offered.indexOf(at ?? value) + (same ? 1 : 0)
    const next = [...offered.slice(from), ...offered.slice(0, from)]
    setAt(next.find((index) => choices[index].label.toLowerCase().startsWith(wanted)) ?? at ?? value)
  }

  function onKeyDown(event: KeyboardEvent) {
    const { key } = event
    if (event.ctrlKey || event.metaKey) return
    const typing = Date.now() - typed.current.when < 700
    const place = offered.indexOf(at ?? value)
    if (key === 'Tab') return setAt(null)
    if (key === 'Escape') {
      if (!isOpen) return
      setAt(null)
    } else if (key === 'Enter' || (key === ' ' && !(isOpen && typing))) {
      if (isOpen) pick(at)
      else setAt(value)
    } else if (key === 'ArrowDown' || key === 'ArrowUp') {
      const next = place + (key === 'ArrowDown' ? 1 : -1)
      setAt(isOpen ? offered[Math.min(Math.max(next, 0), offered.length - 1)] : value)
    } else if (key === 'Home') setAt(offered[0])
    else if (key === 'End') setAt(offered[offered.length - 1])
    else if (key.length === 1 && !event.altKey) find(key)
    else return
    event.preventDefault()
  }

  return (
    <span className="pick" ref={box}>
      <button
        ref={button}
        type="button"
        role="combobox"
        aria-label={name}
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        aria-controls={isOpen ? `${id}-list` : undefined}
        aria-activedescendant={isOpen ? `${id}-${at}` : undefined}
        onClick={() => {
          button.current!.focus() // Safari doesn't by itself
          setAt(isOpen ? null : value)
        }}
        onKeyDown={onKeyDown}
        onBlur={() => setAt(null)}
      >
        {choices[value].label}
        <Icon name="down" size={22} />
      </button>
      {isOpen && (
        <span
          ref={list}
          id={`${id}-list`}
          className="options"
          role="listbox"
          aria-label={name}
          onMouseDown={(event) => event.preventDefault()} // the button keeps the focus
        >
          {offered.map((index) => (
            <span
              key={index}
              id={`${id}-${index}`}
              className={index === at ? 'at' : undefined}
              role="option"
              aria-selected={index === value}
              onMouseMove={() => index !== at && setAt(index)}
              onClick={() => pick(index)}
            >
              <span className="tick">{index === value && <Icon name="tick" size={18} />}</span>
              {choices[index].label}
            </span>
          ))}
        </span>
      )}
    </span>
  )
}
