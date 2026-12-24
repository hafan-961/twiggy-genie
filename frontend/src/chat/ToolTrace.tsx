// What Genie did for one reply: a single line, which opens for the details.
import { Icon } from '../parts.tsx'
import type { ToolEvent } from '../types.ts'
import { inWords, pretty } from '../words.ts'

type Words = { todo: string; doing: string; done: string }
const say = (todo: string, doing: string, done: string): Words => ({ todo, doing, done })

const WORDS: Record<string, Words> = {
  search_restaurants: say('search restaurants', 'Searching restaurants', 'Searched restaurants'),
  get_menu: say('read a menu', 'Reading a menu', 'Read a menu'),
  add_to_cart: say('update the cart', 'Updating the cart', 'Updated the cart'),
  view_cart: say('check the cart', 'Checking the cart', 'Checked the cart'),
  preview_order: say('preview the order', 'Previewing the order', 'Previewed the order'),
  place_order: say('place the order', 'Placing the order', 'Placed the order'),
  track_order: say('track the order', 'Tracking the order', 'Tracked the order'),
  cancel_order: say('cancel the order', 'Cancelling the order', 'Cancelled the order'),
}
const USUAL = say('look up your usual', 'Looking up your usual', 'Looked up your usual')

function wordsFor({ name, args }: ToolEvent) {
  if (name === 'track_order' && args.usual) return USUAL
  return WORDS[name] ?? say(name, name, name)
}

// "You haven't placed an order yet" or "that is over your limit" is an answer, not a failure.
const ANSWERS = new Set([
  'NOT_FOUND',
  'OVER_MAX_TOTAL',
  'DIFFERENT_RESTAURANT',
  'ALLERGEN_BLOCKED',
  'DIET_BLOCKED',
  'RESTAURANT_CLOSED',
  'OTHER_CITY',
  'CART_EMPTY',
  'CONFIRMATION_EXPIRED',
  'CART_CHANGED',
])
const answered = ({ status, summary = '' }: ToolEvent) =>
  status === 'error' && ANSWERS.has(summary.split(': ')[0])

// When refused, these changed nothing, so never say that they did.
const REFUSED: Record<string, string> = {
  add_to_cart: 'Checked the cart',
  preview_order: 'Checked the order',
  place_order: 'Checked the order',
}

function told(tool: ToolEvent) {
  const { todo, done } = wordsFor(tool)
  if (tool.status === 'done') return done
  return answered(tool) ? (REFUSED[tool.name] ?? done) : `Tried to ${todo}`
}

/** "Read a menu and updated the cart": each thing once, however often it took. */
function inOneLine(tools: ToolEvent[]) {
  const things = [...new Set(tools.map((tool) => wordsFor(tool).done))].map((thing) => {
    const calls = tools.filter((tool) => wordsFor(tool).done === thing)
    // The best that came of it: once a retry works, the refusal before it is old news.
    return told(calls.find(({ status }) => status === 'done') ?? calls.find(answered) ?? calls[0])
  })
  // A set again, because a refused preview and a refused order read the same.
  const [first, ...rest] = new Set(things)
  return inWords([first, ...rest.map((text) => text[0].toLowerCase() + text.slice(1))], 'and')
}

/** What came of it: "2 items in cart, ₹286". A refusal starts with a code, which says nothing. */
const outcome = ({ summary = 'no answer' }: ToolEvent) =>
  pretty(summary.replace(/^[A-Z_]+: /, ''))
    .replace('(s)', 's')
    .replace(/\b1 (item|restaurant)s/, '1 $1')

export default function ToolTrace({ tools, working }: { tools: ToolEvent[]; working: boolean }) {
  // Genie looks at the cart before everything else, so that says nothing.
  const others = tools.filter((tool) => tool.name !== 'view_cart')
  if (working) {
    const now = others[others.length - 1]
    return <p className="trace">{now ? wordsFor(now).doing : 'Thinking'}…</p>
  }
  if (tools.length === 0) return <p className="trace">Genie</p>
  const line = inOneLine(others.length ? others : tools)
  return (
    <details
      onToggle={({ currentTarget: details }) => {
        // At the end of the chat it opens out of sight.
        if (details.open) details.closest('.genie')?.scrollIntoView({ block: 'nearest' })
      }}
    >
      <summary className="trace">
        <Icon name={/tried to/i.test(line) ? 'cross' : 'tick'} size={15} />
        {line}
        <Icon name="down" size={14} />
      </summary>
      <ol className="steps">
        {tools.map((tool) => (
          <li key={tool.id}>
            {told(tool)}: {outcome(tool)}
            <code>
              {tool.name} {JSON.stringify(tool.args)}
            </code>
          </li>
        ))}
      </ol>
    </details>
  )
}
