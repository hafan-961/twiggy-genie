// The first screen. Most people start as a guest. Logging in and creating an account are one tap
// away, and keep whatever is already filled in.
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, problemOf } from '../api.ts'
import { Button, Logo, Notice } from '../parts.tsx'
import type { FoodValues, Problem, Profile } from '../types.ts'
import { Field, PasswordField } from './Field.tsx'
import { toSend } from './food.ts'
import { AddressAndBudget, FoodFields } from './FoodFields.tsx'

type Props = {
  /** Why they are here again, or empty. */
  note: string
  onSignedIn: (profile: Profile) => void
}

type Way = 'guest' | 'login' | 'create'
const WAYS: Record<Way, { title: string; button: string; working: string; link: string }> = {
  guest: {
    title: 'What do you eat?',
    button: 'Start ordering',
    working: 'Setting up…',
    link: 'Start as a guest',
  },
  login: { title: 'Log in', button: 'Log in', working: 'Logging in…', link: 'Log in' },
  create: {
    title: 'Create an account',
    button: 'Create account',
    working: 'Creating your account…',
    link: 'Create an account',
  },
}

type Form = FoodValues & { email: string; password: string }
const EMPTY: Form = {
  email: '',
  password: '',
  diet: '', // they have to choose: a wrong guess would hide or offer the wrong food
  allergens: [],
  city: 'Bengaluru',
  address: '',
  default_budget: '',
}
type Errors = Partial<Record<'email' | 'password' | 'diet', string>>

const TAKEN = 'That email already has an account.'

/** What we can tell without asking the server. In the order of the fields. */
function check(way: Way, { email, password, diet }: Form): Errors {
  const errors: Errors = {}
  if (way !== 'guest' && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
    errors.email = 'Enter an email address, like name@example.com.'
  }
  if (way === 'login' && !password) errors.password = 'Enter your password.'
  if (way === 'create' && password.length < 8) errors.password = 'Use at least 8 characters.'
  if (way !== 'login' && !diet) {
    errors.diet = 'Choose what you eat first, so I only show food that suits you.'
  }
  return errors
}

/** 32 characters that nobody can guess. */
const random = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, '0'),
  ).join('')

/** A guest is an account like any other, with a made-up email and a password nobody keeps. */
function signIn(way: Way, form: Form) {
  const { email, password } = form
  if (way === 'login') {
    return api<Profile>('/auth/login', { method: 'POST', body: { email, password } })
  }
  const account =
    way === 'guest'
      ? { email: `guest-${random()}@guest.invalid`, password: random() }
      : { email, password }
  return api<Profile>('/auth/signup', { method: 'POST', body: { ...account, ...toSend(form) } })
}

export default function Start({ note, onSignedIn }: Props) {
  const [way, setWay] = useState<Way>('guest')
  const [form, setForm] = useState(EMPTY)
  const [errors, setErrors] = useState<Errors>({})
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const change = (changed: Partial<Form>) => setForm({ ...form, ...changed })

  function go(next: Way) {
    setWay(next)
    setErrors({})
    setProblem(null)
  }

  // Another form came up: start at its heading, not where the link was.
  const heading = useRef<HTMLHeadingElement>(null)
  const shown = useRef(way)
  useEffect(() => {
    if (shown.current !== way) heading.current?.focus()
    shown.current = way
  }, [way])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = event.currentTarget
    /** Says what is wrong, and goes to the first field that is. */
    const refuse = (found: Errors) => {
      setErrors(found)
      fields.querySelector<HTMLInputElement>(`[name=${Object.keys(found)[0]}]`)?.focus()
    }
    setProblem(null)
    const found = check(way, form)
    if (Object.keys(found).length) return refuse(found)
    setErrors({})
    setBusy(true)
    try {
      onSignedIn(await signIn(way, form))
    } catch (error) {
      setBusy(false)
      const code = error instanceof ApiError ? error.code : ''
      // Logging in with fewer than 8 characters is INVALID_INPUT: the server doesn't look those up.
      const mismatch = code === 'BAD_LOGIN' || (way === 'login' && code === 'INVALID_INPUT')
      if (mismatch) {
        refuse({ password: "That email and password don't match. Check both and try again." })
      } else if (code === 'EMAIL_TAKEN') refuse({ email: TAKEN })
      else setProblem(problemOf(error))
    }
  }

  const { title, button, working } = WAYS[way]
  const h2 = (
    <h2 ref={heading} tabIndex={-1}>
      {title}
    </h2>
  )
  const others = (Object.keys(WAYS) as Way[]).filter((each) => each !== way)
  return (
    <main className="start">
      <div className="hero">
        <Logo size={44} onDark />
        <div>
          <h1>
            Twiggy <span>Genie</span>
          </h1>
          <p>
            Say what you feel like eating. I find it, fill your cart, and order only when you say
            yes.
          </p>
        </div>
      </div>
      {/* noValidate: we say what is wrong ourselves, next to the field. */}
      <form noValidate onSubmit={submit}>
        {note && way !== 'create' && (
          <p role="alert" className="why">
            {note}
          </p>
        )}
        {way !== 'guest' && (
          <>
            {h2}
            <div>
              <Field
                name="email"
                label="Email"
                type="email"
                autoComplete={way === 'login' ? 'username' : 'email'}
                maxLength={254}
                value={form.email}
                error={errors.email}
                onChange={(event) => change({ email: event.target.value })}
              />
              {errors.email === TAKEN && (
                <Button className="instead" onClick={() => go('login')}>
                  Log in instead
                </Button>
              )}
            </div>
            <PasswordField
              hint={way === 'create' ? 'At least 8 characters' : undefined}
              autoComplete={way === 'login' ? 'current-password' : 'new-password'}
              value={form.password}
              error={errors.password}
              onChange={(event) => change({ password: event.target.value })}
            />
          </>
        )}
        {way !== 'login' && (
          <FoodFields
            title={way === 'guest' ? h2 : undefined}
            value={form}
            dietError={errors.diet}
            onChange={change}
          />
        )}
        {way === 'create' && <AddressAndBudget value={form} onChange={change} />}
        {problem && (
          <div role="alert">
            <Notice {...problem} />
          </div>
        )}
        <div>
          <Button kind="main" type="submit" busy={busy && working}>
            {button}
          </Button>
          {way === 'guest' && (
            <p className="below">No email needed. This guest account stays in this browser.</p>
          )}
        </div>
        <div className="others">
          <Button kind="quiet" onClick={() => go(others[0])}>
            {WAYS[others[0]].link}
          </Button>
          or
          <Button kind="quiet" onClick={() => go(others[1])}>
            {WAYS[others[1]].link}
          </Button>
        </div>
      </form>
    </main>
  )
}
