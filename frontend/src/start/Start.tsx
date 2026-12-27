// The first screen: log in or create an account, on a bill next to a wish and the dish it brings.
// Whoever is new is asked everything at once. Whatever is filled in stays when they switch.
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, problemOf } from '../api.ts'
import { PROVIDERS } from '../options.ts'
import { Button, Logo, Notice } from '../parts.tsx'
import type { LoginOptions, NewProfile, Problem, Profile } from '../types.ts'
import { tidyAddress, whyBack } from './arrival.ts'
import { Field, PasswordField } from './Field.tsx'
import { missing, stillWrong, toSend, type ProfileErrors } from './food.ts'
import { genieSays } from './genieSays.ts'
import { BudgetField, DeliveryFields, FoodFields, NameField } from './ProfileFields.tsx'
import SocialButtons from './SocialButtons.tsx'
import Wishes from './Wishes.tsx'

type Props = {
  /** Why they are here again, or empty. */
  note: string
  onSignedIn: (profile: Profile) => void
}

/** connect: they came back from Google, Facebook or X with an email that already has an account
 * here. If it has none, they go on with "create". */
type View = 'login' | 'create' | 'connect'
const VIEWS: Record<View, { title: string; button: string; working: string }> = {
  login: { title: 'Log in', button: 'Log in', working: 'Logging in…' },
  create: {
    title: 'Create your account',
    button: 'Create account',
    working: 'Creating your account…',
  },
  connect: {
    title: 'You already have an account',
    button: 'Connect and log in',
    working: 'Connecting…',
  },
}

type Form = NewProfile & { email: string; password: string }
const EMPTY: Form = {
  email: '',
  password: '',
  name: '',
  diet: '', // they have to choose: a wrong guess would hide or offer the wrong food
  allergens: [],
  city: 'Bengaluru',
  address: '',
  address_line2: '',
  pin_code: '',
  phone: '',
  default_budget: '',
}
type Errors = ProfileErrors & { email?: string; password?: string }

const TAKEN = 'That email already has an account.'
const EXPIRED = 'That took too long, so please log in again.'

/** What we can tell without asking the server. `social`: they come from Google, Facebook or X. */
function check(view: View, form: Form, social: boolean): Errors {
  const errors: Errors = view === 'create' ? missing(form) : {}
  if (!social && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email.trim())) {
    errors.email = 'Enter an email address, like name@example.com.'
  }
  if (view === 'create') {
    if (!social && form.password.length < 8) errors.password = 'Use at least 8 characters.'
  } else if (!form.password) errors.password = 'Enter your password.'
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
  const change = (changed: Partial<Form>) => {
    setForm({ ...form, ...changed })
    setErrors(stillWrong(errors, changed))
  }
  const pending = options?.pending ?? null

  useEffect(() => {
    tidyAddress()
    api<LoginOptions>('/auth/options')
      .catch((): LoginOptions => ({ providers: [], pending: null })) // email still works
      .then((found) => {
        setOptions(found)
        if (!found.pending) return
        const { name, has_account } = found.pending
        setForm((before) => ({ ...before, name }))
        setView(has_account ? 'connect' : 'create')
      })
  }, [])

  function go(next: View, wrong: Errors = {}) {
    setView(next)
    setErrors(wrong)
    setProblem(null)
    setWhy('')
  }

  const page = useRef<HTMLElement>(null)
  // Another form came up: start at its heading. Not where the link was.
  const heading = useRef<HTMLHeadingElement>(null)
  const shown = useRef(view)
  useEffect(() => {
    if (shown.current === view) return
    shown.current = view
    heading.current?.focus()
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
      firstOf(fields, found)?.focus()
    }
    setProblem(null)
    const found = check(view, form, pending !== null)
    if (Object.keys(found).length) return refuse(found)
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
      } else if (code === 'EMAIL_TAKEN') refuse({ email: TAKEN })
      else if (code === 'SIGNUP_EXPIRED') anotherWay(EXPIRED)
      else setProblem(problemOf(error))
    }
  }

  const { title, button, working } = VIEWS[view]
  const creating = view === 'create'
  const link = (text: string, onClick: () => void) => (
    <Button kind="quiet" onClick={onClick}>
      {text}
    </Button>
  )
  const another = link('Log in another way', () => anotherWay())
  const social = !pending && options && options.providers.length > 0 && (
    <SocialButtons providers={options.providers} />
  )
  const or = social && <p className="or">{creating ? 'or with your email' : 'or'}</p>
  const email = !pending && (
    <div>
      <Field
        name="email"
        label="Email"
        type="email"
        autoComplete={creating ? 'email' : 'username'}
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
  )
  const password = !(creating && pending) && (
    <PasswordField
      hint={creating ? 'At least 8 characters' : undefined}
      autoComplete={creating ? 'new-password' : 'current-password'}
      value={form.password}
      error={errors.password}
      onChange={(event) => change({ password: event.target.value })}
    />
  )
  const profile = { value: form, errors, onChange: change }
  const main = (
    <>
      {problem && (
        <div role="alert">
          <Notice {...problem} />
        </div>
      )}
      <Button kind="main" type="submit" busy={busy && working}>
        {button}
      </Button>
    </>
  )
  return (
    <main className={`start ${creating ? 'creating' : ''}`} ref={page}>
      {/* First, so that the keyboard gets here before the tiffin. */}
      <div className="card">
        {options && (
          // Every form is a new bill. noValidate: we say what is wrong ourselves, next to the field.
          <form key={view} className="slip" noValidate onSubmit={submit}>
            <header>
              <div className="brand-row">
                <Logo size={34} />
                <h1>Twiggy Genie</h1>
              </div>
              <h2 ref={heading} tabIndex={-1}>
                {title}
              </h2>
              {why && (
                <p role="alert" className="why">
                  {why}
                </p>
              )}
              {view === 'login' && !why && <p className="says">Welcome back. What are we eating today?</p>}
              {creating && <p className="says">{genieSays(form)}</p>}
            </header>
            {view === 'login' && (
              <>
                {email}
                {password}
                {main}
                {or}
                {social}
                <div className="others">New here? {link('Create an account', () => go('create'))}</div>
              </>
            )}
            {view === 'connect' && pending && (
              <>
                <p>
                  It uses <b>{pending.email}</b>. Enter its password once, and from then on you can
                  log in with {PROVIDERS[pending.provider]}.
                </p>
                {password}
                {main}
                <div className="others">
                  {link('Make a new account', () => go('create'))}
                  {another}
                </div>
              </>
            )}
            {creating && (
              <>
                <div className="you">
                  {social}
                  {or}
                  {pending && <NewWith {...pending} />}
                  <NameField {...profile} />
                  {email}
                  {password}
                  {pending && <DeliveryFields {...profile} />}
                </div>
                <div className="food">
                  <FoodFields {...profile} />
                  {pending && <BudgetField {...profile} />}
                </div>
                {!pending && (
                  <DeliveryFields {...profile}>
                    <BudgetField {...profile} />
                  </DeliveryFields>
                )}
                <footer>
                  {main}
                  <div className="others">
                    {pending ? another : <>Already have an account? {link('Log in', () => go('login'))}</>}
                  </div>
                </footer>
              </>
            )}
          </form>
        )}
      </div>
      <Wishes page={page} />
    </main>
  )
}

/** The first field on the screen with something wrong. */
const firstOf = (form: HTMLFormElement, wrong: Errors) =>
  [...form.elements].find(
    (field): field is HTMLInputElement => field instanceof HTMLInputElement && field.name in wrong,
  )

/** Who Google, Facebook or X says they are. Not everyone shares an email. */
function NewWith({ provider, email, has_account }: NonNullable<LoginOptions['pending']>) {
  const name = PROVIDERS[provider]
  if (!email || has_account) return <p>You'll log in with {name}, no email needed.</p>
  return (
    <p>
      You'll log in with {name}, as <b>{email}</b>.
    </p>
  )
}
