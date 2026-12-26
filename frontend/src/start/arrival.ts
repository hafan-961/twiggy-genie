// The server sends people back to "/?login=..." if logging in with Google, Facebook or X failed.
import { PROVIDERS } from '../options.ts'
import type { Provider } from '../types.ts'

const FAILED = "That login didn't work. Try again, or log in another way."
const WHY: Record<string, string> = {
  login_cancelled: 'You stopped before you were logged in. Nothing has changed.',
  rate_limited: 'That was a lot at once. Wait a minute, then try again.',
}

/** What to tell them, or empty. */
export function whyBack() {
  const code = new URLSearchParams(location.search).get('login')
  if (!code) return ''
  const other = PROVIDERS[code.replace('use_', '') as Provider]
  if (other) return `That email already has an account here. Continue with ${other} to open it.`
  return WHY[code] ?? FAILED
}

/** So that a reload doesn't tell them again. */
export function tidyAddress() {
  if (location.search) history.replaceState(null, '', location.pathname + location.hash)
}
