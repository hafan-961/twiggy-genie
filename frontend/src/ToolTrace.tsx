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
const MARKS = { running: '…', done: '✓', error: '✕' }

export default function ToolTrace({ tools }: { tools: ToolEvent[] }) {
  if (tools.length === 0) return null
  return (
    <ul className="mb-2 space-y-1 text-xs text-stone-500">
      {tools.map((tool) => (
        <li key={tool.id}>
          <details>
            <summary className={`cursor-pointer ${tool.status === 'error' ? 'text-red-700' : ''}`}>
              {MARKS[tool.status]} {LABELS[tool.name] || tool.name}
              {tool.summary && ` · ${tool.summary}`}
            </summary>
            <pre className="mt-1 overflow-x-auto rounded bg-stone-100 p-2">
              {tool.name} {JSON.stringify(tool.args)}
            </pre>
          </details>
        </li>
      ))}
    </ul>
  )
}
