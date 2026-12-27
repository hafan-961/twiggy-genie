// What opens from a friend's link: who asks, your name, and then the dishes. No account needed, and
// if you have one, your own cart stays as it is.
import { useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, problemOf } from '../api.ts'
import { Button, Notice } from '../parts.tsx'
import { Field } from '../start/Field.tsx'
import type { Problem } from '../types.ts'
import GuestPage from './GuestPage.tsx'
import { keepSecret, keptSecret } from './kept.ts'
import { Over, Slip } from './Slip.tsx'
import type { Invitation } from './types.ts'
import { isOver } from './useGuest.ts'
import { asWho } from './who.ts'

const LONGEST_NAME = 20 // as in app/api/groups.py

export default function JoinPage({ link }: { link: string }) {
  const [secret, setSecret] = useState(() => keptSecret(link))
  if (secret) return <GuestPage secret={secret} />
  return (
    <Invite
      link={link}
      onJoined={(given) => {
        keepSecret(link, given)
        setSecret(given)
      }}
    />
  )
}

type InviteProps = { link: string; onJoined: (secret: string) => void }

function Invite({ link, onJoined }: InviteProps) {
  const [invitation, setInvitation] = useState<Invitation | null>(null)
  const [over, setOver] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [name, setName] = useState('')
  const [wrong, setWrong] = useState('')
  const [busy, setBusy] = useState(false)

  const fail = (error: unknown) => {
    if (isOver(error)) setOver(true)
    else setProblem(problemOf(error))
  }
  const look = () => {
    api<Invitation>('/join/look', { method: 'POST', body: { link } }).then((found) => {
      setInvitation(found)
      setProblem(null)
    }, fail)
  }
  useEffect(look, [link])

  async function join(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const field = event.currentTarget.elements.namedItem('name') as HTMLInputElement
    const refuse = (why: string) => {
      setWrong(why)
      field.focus()
    }
    if (!name.trim()) return refuse('Enter your first name.')
    setBusy(true)
    setProblem(null)
    try {
      const body = { link, name }
      onJoined((await api<{ secret: string }>('/join', { method: 'POST', body })).secret)
    } catch (error) {
      setBusy(false)
      const code = error instanceof ApiError ? error.code : ''
      if (code === 'INVALID_INPUT') refuse('Use only letters.')
      else if (code === 'NAME_TAKEN') refuse((error as ApiError).message)
      else fail(error)
    }
  }

  if (over) return <Over placed={false} />
  return (
    <Slip title={invitation ? `Order with ${asWho(invitation.host)}` : ''}>
      {invitation && (
        <form noValidate onSubmit={join}>
          <p>
            Add what you'd like to a shared cart in {invitation.city}. You don't need an account, and{' '}
            {asWho(invitation.host)} places the order.
          </p>
          <Field
            name="name"
            label="Your first name"
            hint="Everyone in the group sees it."
            error={wrong}
            aria-required="true"
            autoComplete="given-name"
            autoCapitalize="words"
            maxLength={LONGEST_NAME}
            value={name}
            onChange={(event) => {
              setName(event.target.value)
              setWrong('')
            }}
          />
          <Button kind="main" type="submit" busy={busy && 'Joining…'}>
            Join
          </Button>
        </form>
      )}
      {!invitation && !problem && (
        <p role="status" aria-busy="true">
          Opening the group…
        </p>
      )}
      {problem && (
        <div role="alert">
          <Notice {...problem}>{!invitation && <Button onClick={look}>Try again</Button>}</Notice>
        </div>
      )}
    </Slip>
  )
}
