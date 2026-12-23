// The tools Genie called for one reply, so you can see what it actually did.
import type { ToolEvent } from './types.ts'

const LABELS: Record<string, string> = {
  search_restaurants: 'Searched restaurants',
  get_menu: 'Read a menu',
  add_to_cart: 'Updated the cart',
  view_cart: 'Checked the cart',
  preview_order: 'Previewed the order',
  place_order: 'Placed the order',
  track_order: 'Tracked the order',
  cancel_order: 'Cancelled the order',
}
function label(tool: ToolEvent) {
  if (tool.name === 'track_order' && tool.args.usual) return 'Looked up your usual'
  return LABELS[tool.name] || tool.name
}

const MARKS = { running: '…', done: '✓', error: '✕' }
const NOT_FOUND = 'NOT_FOUND: ' // an answer, not a failure: "You haven't placed an order yet."

export default function ToolTrace({ tools }: { tools: ToolEvent[] }) {
  if (tools.length === 0) return null
  return (
    <ul className="mb-2 space-y-1 text-xs text-stone-500">
      {tools.map((tool) => {
        const missing = tool.summary?.startsWith(NOT_FOUND)
        const status = missing ? 'done' : tool.status
        return (
          <li key={tool.id}>
            <details>
              <summary className={`cursor-pointer ${status === 'error' ? 'text-red-700' : ''}`}>
                {MARKS[status]} {label(tool)}
                {tool.summary && ` · ${tool.summary.replace(NOT_FOUND, '')}`}
              </summary>
              <pre className="mt-1 overflow-x-auto rounded bg-stone-100 p-2">
                {tool.name} {JSON.stringify(tool.args)}
              </pre>
            </details>
          </li>
        )
      })}
    </ul>
  )
}
