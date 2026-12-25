// The first screen: log in or create an account, next to a wish and the dish it brings. Whoever is
// new is asked what they eat before they get in. Whatever is filled in stays when they switch.
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, problemOf } from '../api.ts'
import { PROVIDERS } from '../options.ts'
import { Button, Logo, Notice } from '../parts.tsx'
import type { FoodValues, LoginOptions, Problem, Profile } from '../types.ts'
import { tidyAddress, whyBack } from './arrival.ts'
import { Field, PasswordField } from './Field.tsx'
import { toSend } from './food.ts'
import { AddressAndBudget, FoodFields } from './FoodFields.tsx'
import SocialButtons from './SocialButtons.tsx'
import Wishes from './Wishes.tsx'

type Props = {
  /** Why they are here again, or empty. */
  note: string
  onSignedIn: (profile: Profile) => void
}

/** details: the second step for a new account. connect: they came back from Google, Facebook or X
 * with an email that already has an account here. */
type View = 'login' | 'create' | 'details' | 'connect'
const VIEWS: Record<View, { title: string; button: string; working: string }> = {
  login: { title: 'Log in', button: 'Log in', working: 'Logging in…' },
  create: { title: 'Create an account', button: 'Next', working: '' },
  details: {
    title: 'What do you eat?',
    button: 'Create account',
    working: 'Creating your account…',
  },
  connect: {
    title: 'You already have an account',
    button: 'Connect and log in',
    working: 'Connecting…',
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
const EXPIRED = 'That took too long, so please log in again.'

/** What we can tell without asking the server. In the order of the fields. */
function check(view: View, { email, password, diet }: Form): Errors {
  const errors: Errors = {}
  const asksEmail = view === 'login' || view === 'create'
  if (asksEmail && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
    errors.email = 'Enter an email address, like name@example.com.'
  }
  if (view === 'create' && password.length < 8) errors.password = 'Use at least 8 characters.'
  if ((view === 'login' || view === 'connect') && !password) {
    errors.password = 'Enter your password.'
  }
  if (view === 'details' && !diet) {
    errors.diet = 'Choose what you eat first, so I only show food that suits you.'
  }
  return errors
}

function signIn(view: View, form: Form, social: boolean) {
  const post = (path: string, body: unknown) => api<Profile>(path, { method: 'POST', body })
  const { email, password } = form
  if (view === 'login') return post('/auth/login', { email, password })
  if (view === 'connect') return post('/auth/connect', { password })
  if (social) return post('/auth/finish', toSend(form))
  return post('/auth/signup', { email, password, ...toSend(form) })
}

export default function Start({ note, onSignedIn }: Props) {
  const [options, setOptions] = useState<LoginOptions | null>(null) // null: still asking
  const [view, setView] = useState<View>('login')
  const [form, setForm] = useState(EMPTY)
  const [errors, setErrors] = useState<Errors>({})
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [why, setWhy] = useState(() => note || whyBack())
  const change = (changed: Partial<Form>) => setForm({ ...form, ...changed })
  const pending = options?.pending ?? null

  useEffect(() => {
    tidyAddress()
    api<LoginOptions>('/auth/options')
      .catch((): LoginOptions => ({ providers: [], pending: null })) // email still works
      .then((found) => {
        setOptions(found)
        if (found.pending) setView(found.pending.has_account ? 'connect' : 'details')
      })
  }, [])

  function go(next: View, wrong: Errors = {}) {
    setView(next)
    setErrors(wrong)
    setProblem(null)
    setWhy('')
  }

  const page = useRef<HTMLElement>(null)
  // Another form came up: start at what is wrong in it, or at its heading. Not where the link was.
  const card = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const shown = useRef(view)
  useEffect(() => {
    if (shown.current === view) return
    shown.current = view
    const wrong = card.current?.querySelector<HTMLElement>('input[aria-invalid]')
    ;(wrong ?? heading.current)?.focus()
  }, [view])

  /** They would rather not go on as who Google, Facebook or X says they are. */
  const anotherWay = useCallback((reason = '') => {
    api('/auth/pending', { method: 'DELETE' }).catch(() => {}) // it runs out by itself, too
    setOptions((all) => all && { ...all, pending: null })
    go('login')
    setWhy(reason)
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = event.currentTarget
    /** Says what is wrong, and goes to the first field that is. */
    const refuse = (found: Errors) => {
      setErrors(found)
      fields.querySelector<HTMLInputElement>(`[name=${Object.keys(found)[0]}]`)?.focus()
    }
    setProblem(null)
    const found = check(view, form)
    if (Object.keys(found).length) return refuse(found)
    if (view === 'create') return go('details')
    setErrors({})
    setBusy(true)
    try {
      onSignedIn(await signIn(view, form, pending !== null))
    } catch (error) {
      setBusy(false)
      const code = error instanceof ApiError ? error.code : ''
      // Logging in with fewer than 8 characters is INVALID_INPUT: the server doesn't look those up.
      const mismatch = code === 'BAD_LOGIN' || (view === 'login' && code === 'INVALID_INPUT')
      if (mismatch) {
        refuse({
          password:
            view === 'connect'
              ? "That isn't this account's password. Check it and try again."
              : "That email and password don't match. Check both and try again.",
        })
      } else if (code === 'EMAIL_TAKEN') go('create', { email: TAKEN })
      else if (code === 'SIGNUP_EXPIRED') anotherWay(EXPIRED)
      else setProblem(problemOf(error))
    }
  }

  const { title, button, working } = VIEWS[view]
  const h2 = (
    <h2 ref={heading} tabIndex={-1}>
      {title}
    </h2>
  )
  const asksEmail = view === 'login' || view === 'create'
  const link = (text: string, onClick: () => void) => (
    <Button kind="quiet" onClick={onClick}>
      {text}
    </Button>
  )
  const another = link('Log in another way', () => anotherWay())
  return (
    <main className="start" ref={page}>
      {/* First, so that the keyboard gets here before the tiffin. */}
      <div ref={card} className="card">
        <div className="brand-row">
          <Logo size={34} />
          <h1>Twiggy Genie</h1>
        </div>
        {options && (
          // noValidate: we say what is wrong ourselves, next to the field.
          <form noValidate onSubmit={submit}>
            {why && (
              <p role="alert" className="why">
                {why}
              </p>
            )}
            {view !== 'details' && h2}
            {asksEmail && (
              <div>
                <Field
                  name="email"
                  label="Email"
                  type="email"
                  autoComplete={view === 'login' ? 'username' : 'email'}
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
            )}
            {view === 'connect' && pending && (
              <p>
                It uses <b>{pending.email}</b>. Enter its password once, and from then on you can log
                in with {PROVIDERS[pending.provider]}.
              </p>
            )}
            {view !== 'details' && (
              <PasswordField
                hint={view === 'create' ? 'At least 8 characters' : undefined}
                autoComplete={view === 'create' ? 'new-password' : 'current-password'}
                value={form.password}
                error={errors.password}
                onChange={(event) => change({ password: event.target.value })}
              />
            )}
            {view === 'details' && (
              <>
                <p>
                  {pending && <NewWith {...pending} />}
                  One last step. You can change all of this later in your profile.
                </p>
                <FoodFields title={h2} value={form} dietError={errors.diet} onChange={change} />
                <AddressAndBudget value={form} onChange={change} />
              </>
            )}
            {problem && (
              <div role="alert">
                <Notice {...problem} />
              </div>
            )}
            <Button kind="main" type="submit" busy={busy && working}>
              {button}
            </Button>
            {asksEmail && <SocialButtons providers={options.providers} />}
            <div className="others">
              {view === 'login' && <>New here? {link('Create an account', () => go('create'))}</>}
              {view === 'create' && (
                <>Already have an account? {link('Log in', () => go('login'))}</>
              )}
              {view === 'details' && (pending ? another : link('Back', () => go('create')))}
              {view === 'connect' && link('Make a new account', () => go('details'))}
              {view === 'connect' && another}
            </div>
          </form>
        )}
        <a className="credits" href="/dishes/CREDITS.md" target="_blank">
          Photo credits
        </a>
      </div>
      <Wishes page={page} />
    </main>
  )
}

/** Who Google, Facebook or X says they are. Not everyone shares an email. */
function NewWith({ provider, email, has_account }: NonNullable<LoginOptions['pending']>) {
  const name = PROVIDERS[provider]
  if (!email || has_account) return <>You'll log in with {name}, no email needed. </>
  return (
    <>
      You'll log in with {name}, as <b>{email}</b>.{' '}
    </>
  )
}
