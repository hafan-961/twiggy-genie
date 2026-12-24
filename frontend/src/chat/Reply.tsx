// One answer from Genie: what it did, what it says, and what you can do with that.
import { Button, Logo, Notice } from '../parts.tsx'
import type { GenieMessage } from '../types.ts'
import { useWide } from '../useWide.ts'
import { pretty } from '../words.ts'
import type { ChatProps } from './Chat.tsx'
import DishCards from './DishCards.tsx'
import RestaurantCards from './RestaurantCards.tsx'
import ToolTrace from './ToolTrace.tsx'

type Props = Pick<ChatProps, 'chat' | 'items' | 'restaurant' | 'onAdd' | 'onQuantity'> & {
  message: GenieMessage
  last: boolean // nothing has been said since
  onSay: (text: string) => void
  onRetry: () => void
}

// The only quoted words that become buttons: replies can hold dish names we do not trust.
const SAYINGS = [
  { say: 'No limit', label: 'No limit' },
  { say: 'Menu', label: 'See the menu' },
  { say: 'Checkout', label: 'Review order' },
]

export default function Reply({ message, last, chat, onSay, onRetry, ...cart }: Props) {
  const wide = useWide()
  const { parts, tools, problem } = message
  const working = last && chat.busy
  const silent = parts.length === 0 && !problem
  const looking = ['search_restaurants', 'get_menu'].includes(tools[tools.length - 1]?.name)
  // Those have their own buttons
  const offers = parts.some((part) => part.kind === 'dishes' || part.kind === 'restaurants')
  const yesOrNo = last && chat.yesOrNo && !chat.busy && !offers
  const sayings = last && !chat.busy && !yesOrNo ? sayingsIn(parts) : []
  return (
    <div className="genie">
      <Logo size={wide ? 40 : 34} steaming={working} />
      <div>
        <span className="sr-only">Genie:</span>
        <ToolTrace tools={tools} working={working && silent} />
        {working && silent && looking && <GhostCards />}
        {parts.map((part, index) => {
          if (part.kind === 'text') {
            return (
              <p key={index} className="said">
                {pretty(part.text)}
              </p>
            )
          }
          if (part.kind === 'bill') {
            return (
              <div key={index}>
                <p className="said">Your bill is ready. Confirm it there, or just say yes.</p>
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
              <div key={index}>
                <p className="said">{pretty(part.list.heading)}</p>
                <RestaurantCards list={part.list} busy={chat.busy} onSay={onSay} />
              </div>
            )
          }
          const { heading, ending } = part.list
          return (
            <div key={index}>
              <p className="said">{pretty(heading)}</p>
              <DishCards list={part.list} locked={chat.settling} {...cart} />
              {ending && <p className="said">{pretty(ending)}</p>}
            </div>
          )
        })}
        {yesOrNo && (
          <div className="answers">
            <Button onClick={() => onSay('Yes')}>Yes</Button>
            <Button onClick={() => onSay('No')}>No</Button>
          </div>
        )}
        {sayings.length > 0 && (
          <div className="answers">
            {sayings.map(({ say, label }) => (
              <Button key={say} onClick={() => onSay(say)}>
                {label}
              </Button>
            ))}
          </div>
        )}
        {problem && (
          <Notice title={problem.title} text={problem.text}>
            {last && problem.again && !chat.busy && <Button onClick={onRetry}>Try again</Button>}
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

/** Where the dishes will be, while Genie looks for them. */
function GhostCards() {
  return (
    <div className="offer" aria-hidden="true">
      <div className="dishes">
        {[1, 2, 3].map((card) => (
          <div key={card} className="ghost">
            <i />
            <i />
            <i />
          </div>
        ))}
      </div>
    </div>
  )
}
