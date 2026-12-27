import { useLayoutEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { DIETS } from './options.ts'
import { Button, Icon, IconButton, Logo } from './parts.tsx'
import { link } from './useRoute.ts'
import { onlyByName } from './start/food.ts'
import StopAvoiding from './start/StopAvoiding.tsx'
import type { ChatRule } from './start/chatRules.ts'
import StopInChat from './start/StopInChat.tsx'
import type { Profile } from './types.ts'
import { useWide } from './useWide.ts'
import { allergenName, inWords, isLabelled } from './words.ts'

type Props = {
  /** The first part of the address. Empty: the chat. */
  page?: string
  profile: Profile
  avoid: string[] // from the profile, and said in the chat
  chatDiet?: string | null // asked for in the chat
  busy: boolean // Genie is still answering
  /** Take back what was only said in the chat. */
  onStopInChat: (rule: ChatRule) => void
  /** Something has been said. */
  chatting: boolean
  onStartOver: () => void
  onProfile: () => void
  /** Ordering with friends. On a phone an empty cart has no place of its own to start it from. */
  onGroup: () => void
  onSaved: (profile: Profile) => Promise<void>
  /** Set while the bill next to the page is closed: this opens it. */
  cart: { label: string; onShow: () => void } | null
}

export default function Header({ page = '', chatting, onStartOver, onGroup, cart, ...rest }: Props) {
  const wide = useWide()
  const back = chatting ? 'Back to chat' : 'Ask Genie'
  return (
    <header className="top">
      <a className="brand" href={link.home} aria-label="Twiggy Genie, start">
        <Logo size={34} />
        <span>Twiggy Genie</span>
      </a>
      <nav aria-label="Browse">
        <a href={link.dishes} aria-current={page.startsWith('dish') ? 'page' : undefined}>
          Dishes
        </a>
        <a href={link.restaurants} aria-current={page === 'restaurants' ? 'page' : undefined}>
          Restaurants
        </a>
      </nav>
      <Rules {...rest} />
      <div className="right">
        {page && (chatting || page !== 'home') ? (
          <a className={wide ? 'link' : 'icon-btn'} href={link.genie} title={wide ? undefined : back}>
            {wide ? back : <Icon name="chat" />}
            {!wide && <span className="sr-only">{back}</span>}
          </a>
        ) : (
          chatting &&
          (wide ? (
            <Button kind="quiet" onClick={onStartOver}>
              New chat
            </Button>
          ) : (
            <IconButton label="New chat" icon="pen" onClick={onStartOver} />
          ))
        )}
        {!wide && <IconButton label="Order with friends" icon="people" onClick={onGroup} />}
        <IconButton label="Your profile" icon="person" onClick={rest.onProfile} />
        {cart && (
          <Button className="show-cart" onClick={cart.onShow}>
            {cart.label}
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
  chatDiet,
  busy,
  onStopInChat,
  onProfile,
  onSaved,
}: Pick<
  Props,
  'profile' | 'avoid' | 'chatDiet' | 'busy' | 'onStopInChat' | 'onProfile' | 'onSaved'
>) {
  const row = useRef<HTMLDivElement>(null)
  const first = useRef<HTMLButtonElement>(null)
  const [stopping, setStopping] = useState<string | null>(null) // the allergy they tapped
  const [inChat, setInChat] = useState<ChatRule | null>(null) // or one that was said in the chat

  const nameOf = (diet: string) => (DIETS.find(({ id }) => id === diet) ?? DIETS[0]).short
  // "Avoid non veg" counts for the chat only. In a Jain's or a vegetarian's it changes nothing.
  const stricter = chatDiet && chatDiet !== profile.diet && profile.diet !== 'jain'
  const diet = stricter ? `${nameOf(chatDiet)} in this chat` : nameOf(profile.diet)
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
  // With nothing to leave out there is little to say, so on a narrow page this gives way.
  const free = profile.diet === 'nonveg' && rules.length === 0 && !stricter
  return (
    <div
      className={`rules ${free ? 'free' : ''}`}
      role="group"
      aria-label="Your food rules"
      ref={row}
    >
      <button
        ref={first}
        type="button"
        title={stricter ? 'Remove this from the chat' : 'Change what you eat'}
        aria-label={`You eat ${diet.toLowerCase()}. ${stricter ? 'Remove' : 'Change'} it`}
        onClick={stricter ? () => setInChat({ diet: chatDiet }) : onProfile}
      >
        <span className="chip on">
          <Icon name="tick" size={14} />
          {diet}
          {stricter && <Icon name="cross" size={12} />}
        </span>
      </button>
      {rules.slice(0, fit.room).map((id) => (
        <Avoiding
          key={id}
          allergen={id}
          inChat={!saved(id)}
          onStop={() => (saved(id) ? setStopping(id) : setInChat({ allergen: id }))}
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
          if (document.activeElement === document.body) first.current?.focus()
        }}
      />
      <StopInChat
        rule={inChat}
        busy={busy}
        onStop={onStopInChat}
        onClose={() => setInChat(null)}
      />
    </div>
  )
}

type AvoidingProps = {
  allergen: string
  inChat: boolean // only said in the chat, so not in the profile
  onStop: () => void
}

/** "No soy". It says so if restaurants don't label it: then nobody can be sure. */
function Avoiding({ allergen, inChat, onStop }: AvoidingProps) {
  const name = allergenName(allergen)
  const sure = isLabelled(allergen)
  const notes = [...(inChat ? ['Said in this chat'] : []), ...(sure ? [] : [onlyByName(name)])]
  const label = `Stop avoiding ${name}`
  return (
    <button
      type="button"
      title={notes.join('. ') || label}
      aria-label={[label, ...notes].join('. ')}
      onClick={onStop}
    >
      <span className={`chip ${sure ? 'on' : 'unsure'}`}>
        {sure ? <Icon name="tick" size={14} /> : <Icon name="unsure" size={16} />}
        No {name}
        <Icon name="cross" size={12} />
      </span>
    </button>
  )
}
