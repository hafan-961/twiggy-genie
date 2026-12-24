// For people who want to order from Claude, Cursor or another assistant: the address to add there,
// and a token that lets it in.
import { useRef, useState } from 'react'
import { api, problemOf } from '../api.ts'
import { Button, Notice } from '../parts.tsx'
import type { Problem } from '../types.ts'

function Copyable({ name, text, focus }: { name: string; text: string; focus?: boolean }) {
  const [copied, setCopied] = useState(false)
  const box = useRef<HTMLElement>(null)

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      // The browser doesn't let us. Select it, so that it's one key or one tap away.
      window.getSelection()?.selectAllChildren(box.current!)
    }
  }

  return (
    <div className="copyable">
      <code ref={box}>{text}</code>
      <Button autoFocus={focus} onClick={copy}>
        <span>
          {copied ? 'Copied' : 'Copy'}
          <span className="sr-only"> the {name}</span>
        </span>
      </Button>
      <span className="sr-only" role="status">
        {copied && 'Copied'}
      </span>
    </div>
  )
}

export default function AssistantToken() {
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)

  async function create() {
    setBusy(true)
    setProblem(null)
    try {
      setToken((await api<{ token: string }>('/tokens', { method: 'POST' })).token)
    } catch (error) {
      setProblem(problemOf(error))
    }
    setBusy(false)
  }

  return (
    <section aria-labelledby="assistant">
      <h3 id="assistant">Use Twiggy from your own assistant</h3>
      <p>
        Add this address to Claude, Cursor or any other MCP client, and use a token from here as
        the bearer token.
      </p>
      <Copyable name="address" text={`${window.location.origin}/mcp`} />
      {token ? (
        <>
          <Copyable name="token" text={token} focus />
          <p className="hint">It acts as you, so keep it private. You'll see it only once.</p>
        </>
      ) : (
        <Button busy={busy && 'Creating…'} onClick={create}>
          Create a token
        </Button>
      )}
      {problem && (
        <div role="alert">
          <Notice {...problem} />
        </div>
      )}
    </section>
  )
}
