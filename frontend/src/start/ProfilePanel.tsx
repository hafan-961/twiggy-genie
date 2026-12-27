// The profile, in a drawer on the right: name, food rules, address and budget, what Genie remembers,
// a token for other assistants, and the way out.
import { useEffect, useState, type FormEvent } from 'react'
import { api, problemOf } from '../api.ts'
import { KNOWN_AREA, PROVIDERS } from '../options.ts'
import { Button, Dialog, Icon, IconButton, Notice } from '../parts.tsx'
import type { NewProfile, Order, Problem, Profile } from '../types.ts'
import { inWords } from '../words.ts'
import AssistantToken from './AssistantToken.tsx'
import { asForm, missing, stillWrong, toSend, type ProfileErrors } from './food.ts'
import Memories from './Memories.tsx'
import PastOrders from './PastOrders.tsx'
import { BudgetField, DeliveryFields, FoodFields, NameField } from './ProfileFields.tsx'

export type ProfileField = 'diet' | 'address' | 'budget'

type Props = {
  profile: Profile
  /** Where to start. null: closed. */
  field: ProfileField | null
  /** What was only said in the chat: "No dairy". */
  inChat: { name: string; stop: () => void }[]
  busy: boolean // Genie is still answering
  onClose: () => void
  onSaved: (profile: Profile) => void
  onAgain: (order: Order) => void
  onLogOut: () => void
}

export default function ProfilePanel({ field, onClose, ...rest }: Props) {
  // Runs after the Dialog has opened, which itself puts the focus on the first button.
  useEffect(() => {
    if (field) document.getElementById(field === 'diet' ? 'profile' : field)?.focus()
  }, [field])
  return (
    <Dialog open={field !== null} onClose={onClose} label="Your profile" className="panel">
      {/* Only there while it is open, so it always starts with what is saved. */}
      {field && <Panel onClose={onClose} {...rest} />}
    </Dialog>
  )
}

function Panel({
  profile,
  inChat,
  busy: answering,
  onClose,
  onSaved,
  onAgain,
  onLogOut,
}: Omit<Props, 'field'>) {
  const saved = asForm(profile)
  const [form, setForm] = useState(saved)
  const [errors, setErrors] = useState<ProfileErrors>({})
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [stayed, setStayed] = useState(false) // open after saving: we don't know their area
  const change = (changed: Partial<NewProfile>) => {
    setForm({ ...form, ...changed })
    setErrors(stillWrong(errors, changed))
  }
  const fields = { value: form, errors, onChange: change }
  const moving = form.city !== profile.city
  const sameAddress =
    form.address !== '' &&
    form.address === profile.address &&
    form.address_line2 === profile.address_line2
  const settled = sameAddress && !moving

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const found = missing(form)
    setErrors(found)
    const [first] = Object.keys(found)
    if (first) return event.currentTarget.querySelector<HTMLElement>(`[name=${first}]`)?.focus()
    const body = toSend(form)
    const same = JSON.stringify(body) === JSON.stringify(toSend(saved))
    // An address from before we knew areas is only looked up when it is saved again.
    if (same && (stayed || !profile.from_centre)) return onClose()
    setBusy(true)
    setProblem(null)
    try {
      const now = await api<Profile>('/profile', { method: 'PATCH', body })
      onSaved(now)
      if (!now.from_centre || settled) return onClose()
      // Say so while they are here to add it.
      setForm(asForm(now))
      setStayed(true)
      setBusy(false)
      requestAnimationFrame(() => document.getElementById('address')?.focus())
    } catch (error) {
      setProblem(problemOf(error))
      setBusy(false)
    }
  }

  return (
    <div className="inside">
      <header>
        <div>
          <h2 id="profile" tabIndex={-1}>
            Your profile
          </h2>
          <p>{whoIs(profile)}</p>
        </div>
        <IconButton label="Close" icon="cross" onClick={onClose} />
      </header>
      {inChat.length > 0 && (
        <section className="in-chat" aria-label="Only in this chat">
          <h3>Only in this chat</h3>
          <div>
            {inChat.map(({ name, stop }) => (
              <button
                key={name}
                type="button"
                disabled={answering}
                aria-label={`Remove “${name}” from this chat`}
                onClick={stop}
              >
                <span className="chip on">
                  {name}
                  <Icon name="cross" size={12} />
                </span>
              </button>
            ))}
          </div>
        </section>
      )}
      <form noValidate onSubmit={save}>
        <NameField {...fields} />
        <FoodFields {...fields} />
        <DeliveryFields
          {...fields}
          cityNote={
            moving
              ? `Restaurants deliver only in their own city, so a cart from ${profile.city} can't come along.${sameAddress ? ' Check your address and pin code, too.' : ''}`
              : ''
          }
          addressNote={settled ? (stayed ? 'Saved. ' : '') + countedFrom(profile) : undefined}
        >
          <BudgetField {...fields} />
        </DeliveryFields>
        {/* Stays in view while you scroll through the fields. */}
        <div className="save">
          {problem && (
            <div role="alert">
              <Notice {...problem} />
            </div>
          )}
          <Button kind="main" type="submit" busy={busy && 'Saving…'}>
            Save changes
          </Button>
        </div>
      </form>
      <PastOrders onAgain={onAgain} />
      <Memories />
      <AssistantToken />
      <p>
        Dish photos are from Wikimedia Commons.{' '}
        <a href="/dishes/CREDITS.md" target="_blank">
          Photo credits
        </a>
        . Where areas are is from{' '}
        <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
          © OpenStreetMap contributors
        </a>
        .{' '}
        <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">
          Weather data by Open-Meteo.com
        </a>
        .
      </p>
      <LogOut onLogOut={onLogOut} />
    </div>
  )
}

/** Where the delivery time starts, so that they can correct it. */
function countedFrom({ area, from_centre, city }: Profile) {
  if (area) return `I count the delivery time from ${area}.`
  if (!from_centre) return ''
  return `I count the delivery time from the middle of ${city}. Name an area I know, like ${KNOWN_AREA[city]}, and it gets more exact.`
}

/** "asha@example.com", "asha@example.com, with Google" or "Logged in with X". */
function whoIs({ email, providers }: Profile) {
  const names = inWords(providers.map((id) => PROVIDERS[id]), 'and')
  if (!email) return `Logged in with ${names}`
  return names ? `${email}, with ${names}` : email
}

function LogOut({ onLogOut }: { onLogOut: () => void }) {
  const [leaving, setLeaving] = useState(false)
  return (
    <Button
      kind="quiet"
      className="out"
      busy={leaving && 'Logging out…'}
      onClick={() => {
        setLeaving(true)
        onLogOut()
      }}
    >
      Log out
    </Button>
  )
}
