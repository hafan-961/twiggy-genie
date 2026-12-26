// One answer from Genie: what it did, what it says, and what you can do with that.
import { useEffect, useState } from 'react'
import { Ghosts } from '../food/Page.tsx'
import PlaceList from '../food/PlaceList.tsx'
import { HINDI } from '../hindi.ts'
import { Button, Logo, Notice } from '../parts.tsx'
import type { Dish, GenieMessage } from '../types.ts'
import { lineOf } from '../talk/spoken.ts'
import { pretty } from '../words.ts'
import type { ChatProps } from './Chat.tsx'
import DishCards from './DishCards.tsx'
import { pause } from './pace.ts'
import ToolTrace from './ToolTrace.tsx'
import Typed from './Typed.tsx'

type Props = Pick<ChatProps, 'chat' | 'shop' | 'food'> & {
  message: GenieMessage
  added: Dish[] // to the cart, with this reply
  last: boolean // nothing has been said since
  onSay: (text: string) => void
  onRetry: () => void
}

// The only quoted words that become buttons: replies can hold dish names we do not trust.
const SAYINGS = [
  { say: 'No limit', label: 'No limit' },
  { say: 'Menu', label: 'See the menu', hinglish: 'Menu dekhein' },
  { say: 'Checkout', label: 'Review order', hinglish: 'Order dekhein' },
  { say: 'Show more', label: 'More dishes' },
  { say: 'कोई लिमिट नहीं', label: 'कोई लिमिट नहीं' },
  { say: 'मेन्यू', label: 'मेन्यू देखें' },
  { say: 'चेकआउट', label: 'ऑर्डर देखें' },
  { say: 'और दिखाओ', label: 'और डिश' },
  { say: 'Koi limit nahi', label: 'Koi limit nahi' },
  { say: 'Aur dikhao', label: 'Aur dishes' },
]

export default function Reply({ message, added, last, chat, shop, food, onSay, onRetry }: Props) {
  const { tools, ai, problem, language } = message
  const own = language && HINDI[language] // instead of the English words
  const voiced = last ? chat.voiced : null
  // What Genie hasn't come to yet isn't there yet.
  const saying = voiced?.started.length ?? 0
  const parts = voiced
    ? message.parts.filter((_, index) => saying > lineOf(voiced.lines, index))
    : message.parts
  const waiting = parts.length < message.parts.length
  const working = last && (chat.busy || (waiting && saying === 0))
  // Only an answer that comes in now flows in, not the old ones after a reload.
  const [live, setLive] = useState(working && !voiced)
  useEffect(() => {
    if (working || !live) return
    const done = setTimeout(() => setLive(false), 3000)
    return () => clearTimeout(done)
  }, [working, live])
  const textOf = (part: (typeof parts)[number]) =>
    part.kind === 'text' ? part.text : part.kind === 'bill' ? '' : part.list.heading
  // Each part waits for the ones above it.
  const waits = parts.map((_, index) => pause(parts.slice(0, index).map(textOf).join(' ')))
  const silent = parts.length === 0 && !problem
  const looking = ['search_restaurants', 'get_menu'].includes(tools[tools.length - 1]?.name)
  // Those have their own buttons
  const offers = parts.some((part) => part.kind === 'dishes' || part.kind === 'restaurants')
  const yesOrNo = last && chat.yesOrNo && !chat.busy && !waiting && !offers
  const sayings = last && !chat.busy && !waiting && !yesOrNo ? sayingsIn(parts) : []
  const picked = !working && !waiting && added.length > 0 && (
    <DishCards dishes={added} shop={shop} known={food.dishes ?? []} />
  )
  return (
    <div className="genie">
      <div className="did">
        <Logo size={26} steaming={working} />
        <span className="sr-only">Genie:</span>
        <ToolTrace tools={tools} ai={ai} working={working && silent} />
      </div>
      <div className="answer">
        {working && silent && looking && <Ghosts />}
        {parts.map((part, index) => {
          if (part.kind === 'text') {
            return (
              <p key={index} className="said">
                <Typed text={pretty(part.text)} live={live} after={waits[index]} voiced={voiced} part={index} />
              </p>
            )
          }
          if (part.kind === 'bill') {
            return (
              <div key={index} className="answer">
                {picked}
                <p className="said">
                  {own?.billHere ?? 'Your bill is ready. Confirm it there, or just say yes.'}
                </p>
                {part.notes.map((note) => (
                  <p key={note} className="said">
                    {pretty(note)}
                  </p>
                ))}
              </div>
            )
          }
          if (part.kind === 'restaurants') {
            return (
              <div key={index} className="answer">
                <p className="said">
                  <Typed text={pretty(part.list.heading)} live={live} after={waits[index]} voiced={voiced} part={index} />
                </p>
                <PlaceList
                  places={part.list.restaurants}
                  busy={chat.busy}
                  onPick={({ name }) => onSay(own?.showMenu(name) ?? `Show the menu of ${name}`)}
                />
              </div>
            )
          }
          const { heading, ending } = part.list
          return (
            <div key={index} className="answer">
              <p className="said">
                <Typed text={pretty(heading)} live={live} after={waits[index]} voiced={voiced} part={index} />
              </p>
              <DishCards dishes={part.list.dishes} said={part.list} shop={shop} known={food.dishes ?? []} />
              {ending && <p className="said">{pretty(ending)}</p>}
            </div>
          )
        })}
        {!parts.some((part) => part.kind === 'bill') && picked}
        {yesOrNo && (
          <div className="answers">
            <Button onClick={() => onSay(own?.yes ?? 'Yes')}>{own?.yes ?? 'Yes'}</Button>
            <Button onClick={() => onSay(own?.no ?? 'No')}>{own?.no ?? 'No'}</Button>
          </div>
        )}
        {sayings.length > 0 && (
          <div className="answers">
            {sayings.map(({ say, label, hinglish }) => (
              <Button key={say} onClick={() => onSay(say)}>
                {(language === 'Hinglish' && hinglish) || label}
              </Button>
            ))}
          </div>
        )}
        {problem && (
          <Notice title={problem.title} text={problem.text}>
            {last && problem.again && !chat.busy && <Button onClick={onRetry}>{own?.tryAgain ?? 'Try again'}</Button>}
          </Notice>
        )}
      </div>
    </div>
  )
}

/** What Genie's own words tell people they can say, such as: say "menu" to see more. */
function sayingsIn(parts: GenieMessage['parts']) {
  const text = parts
    .map((part) => {
      if (part.kind === 'text') return part.text
      return part.kind === 'dishes' ? part.list.ending : ''
    })
    .join('\n')
    .toLowerCase()
  return SAYINGS.filter(({ say }) => text.includes(`"${say.toLowerCase()}"`))
}
