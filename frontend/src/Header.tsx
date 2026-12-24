import { useLayoutEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { DIETS } from './options.ts'
import { Button, Icon, IconButton, Logo } from './parts.tsx'
import { onlyByName } from './start/food.ts'
import StopAvoiding from './start/StopAvoiding.tsx'
import type { Profile } from './types.ts'
import { useWide } from './useWide.ts'
import { allergenName, inWords, isLabelled, rupees } from './words.ts'

type Props = {
  profile: Profile
  avoid: string[] // from the profile, and said in the chat
  canStartOver: boolean
  onStartOver: () => void
  onProfile: () => void
  onSaved: (profile: Profile) => Promise<void>
  /** Set while the bill next to the chat is closed: this brings it back. */
  cart: { dishes: number; total: number; onShow: () => void } | null
}

export default function Header({ canStartOver, onStartOver, cart, ...rest }: Props) {
  const wide = useWide()
  return (
    <header className="top">
      <h1 className="brand">
        <Logo size={wide ? 38 : 34} />
        Twiggy Genie
      </h1>
      <Rules {...rest} />
      <div className="right">
        {canStartOver &&
          (wide ? (
            <Button kind="quiet" onClick={onStartOver}>
              New chat
            </Button>
          ) : (
            <IconButton label="New chat" icon="pen" onClick={onStartOver} />
          ))}
        <IconButton label="Your profile" icon="person" onClick={rest.onProfile} />
        {cart && (
          <Button autoFocus onClick={cart.onShow}>
            {cart.dishes ? `Cart (${cart.dishes}), ${rupees(cart.total)}` : 'Cart'}
          </Button>
        )}
      </div>
    </header>
  )
}

/** Genie leaves out whatever doesn't fit these, so they stay in sight: as many as there is room
 * for, then "+2 more". */
function Rules({
  profile,
  avoid,
  onProfile,
  onSaved,
}: Omit<Props, 'canStartOver' | 'onStartOver' | 'cart'>) {
  const row = useRef<HTMLDivElement>(null)
  const count = useRef<HTMLButtonElement>(null)
  const [stopping, setStopping] = useState<string | null>(null) // the allergy they tapped

  const diet = (DIETS.find(({ id }) => id === profile.diet) ?? DIETS[0]).short
  const saved = (id: string) => profile.allergens.includes(id) // the others were said in the chat
  // What nobody can check comes first, so that it isn't the one behind "+2 more".
  const rules = [...avoid.filter((id) => !isLabelled(id)), ...avoid.filter(isLabelled)]

  // How many there is room for. An object, because a new one always makes React render, and so
  // measure, again. The same number wouldn't.
  const [fit, setFit] = useState({ room: rules.length })
  // One fewer until they fit. The browser paints only the last try.
  useLayoutEffect(() => {
    const { scrollWidth, clientWidth } = row.current!
    if (scrollWidth > clientWidth && fit.room > 0) setFit({ room: fit.room - 1 })
  }, [fit])
  // Another width, or other chips: start again from all of them.
  const all = rules.length
  const chips = [diet, ...rules, ...profile.allergens].join()
  useLayoutEffect(() => {
    const again = () => setFit({ room: all })
    again()
    // flushSync: at once, or the browser would paint the old chips first, with one cut off.
    const sizes = new ResizeObserver(() => flushSync(again))
    sizes.observe(row.current!)
    document.fonts.ready.then(again) // until then the letters had other widths
    return () => sizes.disconnect()
  }, [all, chips])

  const hidden = rules.slice(fit.room).map((id) => `no ${allergenName(id)}`)
  const active = rules.length + 1
  return (
    <div className="rules" role="group" aria-label="Your food rules" ref={row}>
      <button
        ref={count}
        type="button"
        className="count"
        title="Change your food rules"
        aria-label={
          active === 1
            ? '1 food rule is active. Change it'
            : `${active} food rules are active. Change them`
        }
        onClick={onProfile}
      >
        {active} active
      </button>
      <button
        type="button"
        title="Change what you eat"
        aria-label={`You eat ${diet.toLowerCase()}. Change it`}
        onClick={onProfile}
      >
        <span className="chip on">
          <Icon name="tick" size={14} />
          {diet}
        </span>
      </button>
      {rules.slice(0, fit.room).map((id) => (
        <Avoiding
          key={id}
          allergen={id}
          onStop={saved(id) ? () => setStopping(id) : undefined}
          onProfile={onProfile}
        />
      ))}
      {hidden.length > 0 && (
        <button
          type="button"
          title={`Also ${inWords(hidden, 'and')}`}
          aria-label={`${hidden.length} more: ${inWords(hidden, 'and')}. See them all`}
          onClick={onProfile}
        >
          <span className="chip">+{hidden.length} more</span>
        </button>
      )}
      <StopAvoiding
        allergen={stopping}
        onSaved={onSaved}
        onClose={() => {
          setStopping(null)
          // The browser goes back to the chip they tapped. If that is gone, there is no focus.
          if (document.activeElement === document.body) count.current?.focus()
        }}
      />
    </div>
  )
}

type AvoidingProps = {
  allergen: string
  onStop?: () => void // only for what is in the profile
  onProfile: () => void
}

/** "No soy". It says so if restaurants don't label it: then nobody can be sure. */
function Avoiding({ allergen, onStop, onProfile }: AvoidingProps) {
  const name = allergenName(allergen)
  const sure = isLabelled(allergen)
  const notes = [...(onStop ? [] : ['Said in this chat']), ...(sure ? [] : [onlyByName(name)])]
  const label = onStop ? `Stop avoiding ${name}` : `No ${name}`
  return (
    <button
      type="button"
      title={notes.join('. ') || label}
      aria-label={[label, ...notes].join('. ')}
      onClick={onStop ?? onProfile}
    >
      <span className={`chip ${sure ? 'on' : 'unsure'}`}>
        {sure ? <Icon name="tick" size={14} /> : <Icon name="unsure" size={16} />}
        No {name}
        {onStop && <Icon name="cross" size={12} />}
      </span>
    </button>
  )
}
