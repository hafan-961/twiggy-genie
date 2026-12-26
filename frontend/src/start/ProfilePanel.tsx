// The profile, in a drawer on the right: name, food rules, address and budget, what Genie remembers,
// a token for other assistants, and the way out.
import { useEffect, useState, type FormEvent } from 'react'
import { api, problemOf } from '../api.ts'
import { PROVIDERS } from '../options.ts'
import { Button, Dialog, IconButton, Notice } from '../parts.tsx'
import type { NewProfile, Order, Problem, Profile } from '../types.ts'
import { inWords } from '../words.ts'
import AssistantToken from './AssistantToken.tsx'
import { missing, stillWrong, toSend, type ProfileErrors } from './food.ts'
import Memories from './Memories.tsx'
import PastOrders from './PastOrders.tsx'
import { DeliveryFields, FoodFields, NameField } from './ProfileFields.tsx'

export type ProfileField = 'diet' | 'address' | 'budget'

type Props = {
  profile: Profile
  /** Where to start. null: closed. */
  field: ProfileField | null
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

function Panel({ profile, onClose, onSaved, onAgain, onLogOut }: Omit<Props, 'field'>) {
  const saved: NewProfile = { ...profile, default_budget: profile.default_budget ?? '' }
  const [form, setForm] = useState(saved)
  const [errors, setErrors] = useState<ProfileErrors>({})
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const change = (changed: Partial<NewProfile>) => {
    setForm({ ...form, ...changed })
    setErrors(stillWrong(errors, changed))
  }
  const fields = { value: form, errors, onChange: change }
  const moving = form.city !== profile.city
  const sameAddress = form.address !== '' && form.address === profile.address

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const found = missing(form)
    setErrors(found)
    const [first] = Object.keys(found)
    if (first) return event.currentTarget.querySelector<HTMLElement>(`[name=${first}]`)?.focus()
    const body = toSend(form)
    if (JSON.stringify(body) === JSON.stringify(toSend(saved))) return onClose()
    setBusy(true)
    setProblem(null)
    try {
      onSaved(await api<Profile>('/profile', { method: 'PATCH', body }))
      onClose()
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
      <form noValidate onSubmit={save}>
        <NameField {...fields} />
        <FoodFields {...fields} />
        <DeliveryFields
          {...fields}
          cityNote={
            moving
              ? `Restaurants deliver only in their own city, so a cart from ${profile.city} can't come along.${sameAddress ? ' Check your address, too.' : ''}`
              : ''
          }
        />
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
      </p>
      <LogOut onLogOut={onLogOut} />
    </div>
  )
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
