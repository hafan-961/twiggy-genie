// Calls to the server. The login cookie is sent automatically.
import { HINDI } from './hindi.ts'
import type { ChatEvent, Language, Problem } from './types.ts'
import { pretty } from './words.ts'

/** The server said no. `code` is stable, `message` is for people. */
export class ApiError extends Error {
  code: string
  status: number
  constructor(code: string, message: string, status = 0) {
    super(message)
    this.code = code
    this.status = status
  }
}

let onSignedOut: (() => void) | null = null
/** What to do if the server no longer knows us, whichever call finds out. */
export function whenSignedOut(run: (() => void) | null) {
  onSignedOut = run
}

async function send(path: string, method: string, body: unknown, extra: Record<string, string> = {}) {
  const response = await fetch('/api' + path, {
    method,
    headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...extra },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (response.ok) return response
  const { code, message } = await response.json().catch(() => ({}))
  if (code === 'UNAUTHORIZED') onSignedOut?.()
  throw new ApiError(
    code ?? (response.status < 500 ? 'INVALID_INPUT' : 'SERVER_DOWN'),
    message ?? 'Please check what you entered and try again.',
    response.status,
  )
}

export async function api<T = null>(
  path: string,
  {
    method = 'GET',
    body,
    headers,
  }: { method?: string; body?: unknown; headers?: Record<string, string> } = {},
): Promise<T> {
  const response = await send(path, method, body, headers)
  return response.status === 204 ? (null as T) : response.json()
}

/** Sends a chat message and calls onEvent for each event as it arrives. */
export async function chat(
  body: { message: string; conversation_id: string | null },
  onEvent: (event: ChatEvent) => void,
) {
  const response = await send('/chat', 'POST', body)
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  let ended = false
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    const events = buffer.split('\n\n')
    buffer = events.pop() ?? '' // the last piece may be half an event
    for (const event of events) {
      const data: ChatEvent = JSON.parse(event.slice('data: '.length))
      ended ||= data.type === 'done' || data.type === 'error'
      onEvent(data)
    }
  }
  if (!ended) throw new TypeError('The stream stopped early')
}

const PROBLEMS: Record<string, Problem> = {
  MODEL_BUSY: {
    title: "Genie can't answer right now",
    text: 'The AI models behind it are busy. Your cart is safe.',
  },
  TURN_FAILED: {
    title: "That didn't work",
    text: 'Something went wrong on our side. Your cart is still here.',
  },
  SERVER_DOWN: {
    title: "Twiggy isn't answering",
    text: "It's not you, it's our server. Try again in a minute.",
  },
  RATE_LIMITED: {
    title: 'That was a lot at once',
    text: 'Wait a minute, then try again.',
  },
  GENIE_UNAVAILABLE: {
    title: "Genie isn't set up here",
    text: 'This server has no key for an AI model yet.',
  },
}

/** Any error as a title and a reason. */
export function problemOf(error: unknown, language?: Language): Problem {
  if (language) {
    const { problems, dropped } = HINDI[language]
    if (error instanceof TypeError) return dropped
    return problems[error instanceof ApiError ? error.code : ''] ?? problems.TURN_FAILED
  }
  // The browser's own words for a lost connection are "network error" or "Failed to fetch".
  if (error instanceof TypeError) {
    return {
      title: 'The connection dropped',
      text: 'Check your internet, then try again.',
    }
  }
  if (error instanceof ApiError) {
    if (error.code === 'LIMIT_EXCEEDED') {
      return { title: 'Maximum order limit exceeded', text: pretty(error.message) }
    }
    return PROBLEMS[error.code] ?? { title: "That didn't work", text: pretty(error.message) }
  }
  return { title: "That didn't work", text: 'Something went wrong. Please try again.' }
}
