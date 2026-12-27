// Ordering with friends, for the host: a slip above the cart, and what it opens. Friends only add
// dishes: the host still reviews and places the order.
import { useRef, useState } from 'react'
import { problemOf } from '../api.ts'
import { Button, Dialog, IconButton, Notice } from '../parts.tsx'
import type { Problem } from '../types.ts'
import { clock } from '../words.ts'
import type { GroupControl } from './useGroup.ts'

/** "With Ravi and Meera", "With Ravi and 3 more" */
function withWhom(group: GroupControl) {
  const names = group.view?.friends.map(({ name }) => name) ?? []
  if (!names.length) return 'Nobody has joined yet'
  if (group.view?.friends.every(({ done }) => done)) {
    return names.length > 1 ? 'Your friends are done' : `${names[0]} is done`
  }
  const others = names.length > 2 ? `${names.length - 1} more` : names[1]
  return `With ${names[0]}${others ? ` and ${others}` : ''}`
}

export function GroupSlip({ group, onOpen }: { group: GroupControl; onOpen: () => void }) {
  return (
    <button type="button" className="other group-slip" aria-haspopup="dialog" onClick={onOpen}>
      <span>{group.view ? withWhom(group) : 'Order with friends'}</span>
      <b>{group.view ? 'See the group' : 'Get a link'}</b>
    </button>
  )
}

type Props = { group: GroupControl; open: boolean; onClose: () => void }

export function GroupDialog({ group, open, onClose }: Props) {
  return (
    <Dialog open={open} onClose={onClose} label="Order with friends" className="group-dialog">
      {/* Only there while it is open, so it starts afresh each time. */}
      {open && <Inside group={group} onClose={onClose} />}
    </Dialog>
  )
}

function Inside({ group, onClose }: Omit<Props, 'open'>) {
  const { view, url } = group
  const heading = useRef<HTMLHeadingElement>(null)
  const [busy, setBusy] = useState<'' | 'share' | 'stop'>('')
  const [stopping, setStopping] = useState(false) // asked, not yet done
  const [problem, setProblem] = useState<Problem | null>(null)

  async function run(what: 'share' | 'stop') {
    setBusy(what)
    setProblem(null)
    try {
      await group[what]()
      setStopping(false)
      requestAnimationFrame(() => heading.current?.focus()) // the button is gone
    } catch (error) {
      setProblem(problemOf(error))
    }
    setBusy('')
  }

  return (
    <div className="inside">
      <header>
        <h2 ref={heading} tabIndex={-1}>
          Order with friends
        </h2>
        <IconButton label="Close" icon="cross" onClick={onClose} />
      </header>
      {!view && (
        <>
          <p>
            Send friends a link, and they add dishes to your cart. They don't need an account. Only
            you can place the order, and you pay for it.
          </p>
          <p>They see your first name, your city and what is in your cart. Your food rules and budget count for what they add.</p>
        </>
      )}
      {problem && (
        <div role="alert">
          <Notice {...problem} />
        </div>
      )}
      {!view && (
        <Button kind="main" busy={busy === 'share' && 'Making a link…'} onClick={() => run('share')}>
          Get a link
        </Button>
      )}
      {view && url && <Link url={url} until={view.expires_at} />}
      {view && !url && (
        <div className="lost">
          <p>You made the link on another device. A new one replaces it, and your friends stay.</p>
          <Button busy={busy === 'share' && 'Making a link…'} onClick={() => run('share')}>
            Get a new link
          </Button>
        </div>
      )}
      {view && (
        <section aria-labelledby="friends">
          <h3 id="friends">Friends</h3>
          {view.friends.length === 0 && <p>Nobody has joined yet.</p>}
          <ul>
            {view.friends.map(({ name, done, items }) => (
              <li key={name}>
                <b>
                  {name}
                  <small className={done ? 'done' : ''}>{done ? 'Done' : 'Still choosing'}</small>
                </b>
                <span>
                  {items.map((item) => `${item.quantity} × ${item.name}`).join(', ') ||
                    'Nothing added yet'}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {view && !stopping && (
        <Button kind="quiet" className="stop" onClick={() => setStopping(true)}>
          Stop sharing
        </Button>
      )}
      {view && stopping && (
        <Notice
          title="Stop sharing your cart?"
          text="Friends can't add or change anything after that. What they added stays in your cart."
        >
          <Button autoFocus busy={busy === 'stop' && 'Stopping…'} onClick={() => run('stop')}>
            Stop sharing
          </Button>
          <Button kind="quiet" onClick={() => setStopping(false)}>
            Keep sharing
          </Button>
        </Notice>
      )}
    </div>
  )
}

/** To copy, or for the phone's own way of sharing. */
function Link({ url, until }: { url: string; until: string }) {
  const [copied, setCopied] = useState(false)
  const box = useRef<HTMLInputElement>(null)

  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      box.current?.select() // the browser doesn't let us, so it's one key or one tap away
    }
  }
  const send = () =>
    navigator
      .share({ title: 'Twiggy Genie', text: "Add what you'd like to our order:", url })
      .catch(() => {}) // they closed it

  return (
    <div>
      <label htmlFor="group-link">Your link</label>
      <div className="link-row">
        <input
          ref={box}
          id="group-link"
          className="field"
          readOnly
          value={url}
          onFocus={(event) => event.target.select()}
        />
        <Button onClick={copy}>{copied ? 'Copied' : 'Copy link'}</Button>
        {'share' in navigator && <Button onClick={send}>Share</Button>}
      </div>
      <p className="hint">
        It works until {clock(until)}, or until you order. Anyone who has it can add to your cart.
      </p>
      <span className="sr-only" role="status">
        {copied && 'Link copied'}
      </span>
    </div>
  )
}
