// The shared parts every screen is built from. Their looks are in parts.css.
import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { MOST_OF_ONE_DISH } from './options.ts'
import type { VegType } from './types.ts'
import { VEG_WORDS } from './words.ts'

const ICONS = {
  up: 'M12 19.500V5M5.500 11.500 12 5l6.500 6.500',
  mic: 'M12 3.500a3.500 3.500 0 0 1 3.500 3.500v4.500a3.500 3.500 0 0 1-7 0V7A3.500 3.500 0 0 1 12 3.500ZM5 11.500a7 7 0 0 0 14 0M12 18.500V21',
  minus: 'M5 12h14',
  plus: 'M5 12h14M12 5v14',
  down: 'm6 9.500 6 6 6-6',
  tick: 'm5 12.500 5 5L19.500 7',
  cross: 'M6 6l12 12M18 6 6 18',
  bin: 'M4 7h16M9 7V4.500h6V7M6.500 7l.9 13h9.200l.9-13M10 11v5.500M14 11v5.500',
  unsure: 'M9 9.200a3.100 3.100 0 0 1 6 1c0 2.100-3 2.500-3 4.600M12 18.600v.01', // a question mark
  person: 'M12 12.500a4.300 4.300 0 1 0 0-8.600 4.300 4.300 0 0 0 0 8.600ZM4 21c.6-4.200 3.800-5.700 8-5.700s7.400 1.500 8 5.700',
  people: 'M9 11.500a3.700 3.700 0 1 0 0-7.400 3.700 3.700 0 0 0 0 7.400ZM2.500 19.500c.5-3.700 3-5 6.500-5s6 1.300 6.500 5M16 4.600a3.500 3.500 0 0 1 0 6.600M18 14.900c2 .6 3.200 2 3.500 4.600',
  chat: 'M4.500 5.500h15v11h-8.500L6.500 20v-3.500h-2z',
  pen: 'M13 5H7a3 3 0 0 0-3 3v9a3 3 0 0 0 3 3h9a3 3 0 0 0 3-3v-5M18.500 3.300l2.200 2.200-8.200 8.200-3 .8.800-3z',
}

/** Decoration only: the button around it carries the words. */
export function Icon({ name, size = 24 }: { name: keyof typeof ICONS; size?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      aria-hidden="true"
      strokeWidth={size < 20 ? 3 : 2.1}
    >
      <path d={ICONS[name]} />
    </svg>
  )
}

/** A tiffin with a curl of steam. `steaming`: Genie is at work. */
export function Logo({ size, onDark, steaming }: { size: number; onDark?: boolean; steaming?: boolean }) {
  return (
    <svg
      className={`logo ${onDark ? 'on-dark' : ''} ${steaming ? 'steaming' : ''}`}
      width={size}
      height={size}
      viewBox="0 0 48 48"
      aria-hidden="true"
    >
      <path
        className="steam"
        d="M24 17.500c-5.800-1-8.600-3.900-7.400-7.100 1.300-3.400 6.200-3 7.700-5.900.7-1.400.6-2.900 0-4.200 5.500 1.600 8 5.400 6.300 8.900-1.700 3.400-6.100 3.200-6.900 5.700-.3.900-.1 1.800.3 2.600z"
      />
      <path className="handle" d="M9.500 43V22.500c0-3 1.900-5 5-5h19c3.100 0 5 2 5 5V43" />
      <g className="tiers">
        <rect x="13.500" y="21.500" width="21" height="8" rx="2" />
        <rect x="13.500" y="29.500" width="21" height="8" rx="2" />
        <path d="M13.500 37.500h21V43a3.500 3.500 0 0 1-3.500 3.500H17a3.500 3.500 0 0 1-3.500-3.500z" />
      </g>
    </svg>
  )
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  /** main: the one next step on the screen. quiet: a way out. */
  kind?: 'main' | 'plain' | 'quiet'
  /** Working on it: says so, and takes no second tap. The focus stays where it was. */
  busy?: string | false
}

export function Button({ kind = 'plain', busy, className = '', children, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      className={`btn ${kind} ${className}`}
      aria-disabled={busy ? true : undefined}
      onClick={busy ? (event) => event.preventDefault() : rest.onClick}
    >
      {busy || children}
    </button>
  )
}

export function IconButton({
  label,
  icon,
  className = '',
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; icon: keyof typeof ICONS }) {
  return (
    <button type="button" title={label} aria-label={label} className={`icon-btn ${className}`} {...rest}>
      <Icon name={icon} />
    </button>
  )
}

/** The mark printed on every food packet in India. */
export function Mark({ type, big }: { type: VegType; big?: boolean }) {
  return <span className={`mark ${type} ${big ? 'big' : ''}`} role="img" aria-label={VEG_WORDS[type]} />
}

type QuantityProps = {
  name: string
  value: number
  onChange: (value: number) => void
  disabled?: boolean
}

export function Quantity({ name, value, onChange, disabled }: QuantityProps) {
  return (
    <div className="quantity" role="group" aria-label={`How many ${name}`}>
      <button
        type="button"
        aria-label={value === 1 ? `Remove ${name}` : `One less ${name}`}
        disabled={disabled}
        onClick={() => onChange(value - 1)}
      >
        <Icon name="minus" size={18} />
      </button>
      <output>{value}</output>
      <button
        type="button"
        aria-label={`One more ${name}`}
        disabled={disabled || value >= MOST_OF_ONE_DISH}
        onClick={() => onChange(value + 1)}
      >
        <Icon name="plus" size={18} />
      </button>
    </div>
  )
}

/** Something to know or decide: what, why, and the ways on. */
export function Notice({ title, text, children }: { title: string; text: string; children?: ReactNode }) {
  return (
    <div className="notice" role="group" aria-label={title}>
      <p>
        <b>{title}</b>
        {text}
      </p>
      {children && <div className="ways">{children}</div>}
    </div>
  )
}

type DialogProps = {
  open: boolean
  onClose: () => void
  label: string
  className: string
  children: ReactNode
}

/** Covers the page until it is closed: with Escape, or a tap next to it. The browser keeps the
 * focus inside, and puts it back afterwards. */
export function Dialog({ open, onClose, label, className, children }: DialogProps) {
  const box = useRef<HTMLDialogElement>(null)
  const openedAt = useRef(0)
  useEffect(() => {
    if (open) {
      box.current?.showModal()
      openedAt.current = Date.now()
    } else box.current?.close()
  }, [open])
  return (
    <dialog
      ref={box}
      aria-label={label}
      className={`dialog ${className}`}
      onClose={onClose}
      onClick={(event) => {
        // The second tap of a double tap lands here too, just after it opened.
        const early = Date.now() - openedAt.current < 600
        if (event.target === event.currentTarget && !early) onClose()
      }}
    >
      {children}
    </dialog>
  )
}
