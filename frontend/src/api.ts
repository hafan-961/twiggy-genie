// Calls to the server. The login cookie is sent automatically.
import type { ChatEvent } from './types.ts'

export async function api<T = null>(
  path: string,
  { method = 'GET', body }: { method?: string; body?: unknown } = {},
): Promise<T> {
  const response = await fetch('/api' + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  })
  if (response.status === 204) return null as T
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data.message || 'Please check what you entered and try again.')
  }
  return data
}

export function errorText(problem: unknown) {
  // The browser's own words for a lost connection are "network error" or "Failed to fetch".
  if (problem instanceof TypeError) return 'The connection dropped. Please send that again.'
  return problem instanceof Error ? problem.message : 'Something went wrong. Please try again.'
}

// Sends a chat message and calls onEvent for each event as it arrives.
export async function chat(
  body: { message: string; conversation_id: string | null },
  onEvent: (event: ChatEvent) => void,
) {
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok || !response.body) {
    const data = await response.json().catch(() => ({}))
    throw new Error(data.message || 'Chat failed. Please try again.')
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += value
    const events = buffer.split('\n\n')
    buffer = events.pop() ?? '' // the last piece may be half an event
    for (const event of events) onEvent(JSON.parse(event.slice('data: '.length)))
  }
}
