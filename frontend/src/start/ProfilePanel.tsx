// The profile, in a drawer on the right: food rules, address and budget, a token for other
// assistants, and the way out.
import { useEffect, useState, type FormEvent } from 'react'
import { api, problemOf } from '../api.ts'
import { Button, Dialog, IconButton, Notice } from '../parts.tsx'
import type { FoodValues, Problem, Profile } from '../types.ts'
import AssistantToken from './AssistantToken.tsx'
import { toSend } from './food.ts'
import { AddressAndBudget, FoodFields } from './FoodFields.tsx'

export type ProfileField = 'diet' | 'address' | 'budget'

type Props = {
  profile: Profile
  /** Where to start. null: closed. */
  field: ProfileField | null
  onClose: () => void
  onSaved: (profile: Profile) => void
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

function Panel({ profile, onClose, onSaved, onLogOut }: Omit<Props, 'field'>) {
  const saved: FoodValues = { ...profile, default_budget: profile.default_budget ?? '' }
  const [form, setForm] = useState(saved)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const change = (changed: Partial<FoodValues>) => setForm({ ...form, ...changed })
  const guest = profile.email.endsWith('@guest.invalid')
  const moving = form.city !== profile.city
  const sameAddress = form.address !== '' && form.address === profile.address

  async function save(event: FormEvent) {
    event.preventDefault()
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
          <p>{guest ? 'Guest account' : profile.email}</p>
        </div>
        <IconButton label="Close" icon="cross" onClick={onClose} />
      </header>
      <form noValidate onSubmit={save}>
        <FoodFields
          value={form}
          onChange={change}
          cityNote={
            moving
              ? `Restaurants deliver only in their own city, so a cart from ${profile.city} can't come along.${sameAddress ? ' Check your address, too.' : ''}`
              : ''
          }
        />
        <AddressAndBudget value={form} onChange={change} />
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
      <AssistantToken />
      <p>
        Dish photos are from Wikimedia Commons.{' '}
        <a href="/dishes/CREDITS.md" target="_blank">
          Photo credits
        </a>
      </p>
      <LogOut guest={guest} onLogOut={onLogOut} />
    </div>
  )
}

function LogOut({ guest, onLogOut }: { guest: boolean; onLogOut: () => void }) {
  const [asking, setAsking] = useState<boolean | null>(null) // null: not asked yet
  const [leaving, setLeaving] = useState(false)
  const leave = () => {
    setLeaving(true)
    onLogOut()
  }
  if (!asking) {
    return (
      <Button
        kind="quiet"
        className="out"
        autoFocus={asking === false}
        busy={leaving && 'Logging out…'}
        onClick={guest ? () => setAsking(true) : leave}
      >
        Log out
      </Button>
    )
  }
  return (
    <div role="alert">
      <Notice
        title="Log out for good?"
        text="You can't get back into a guest account. Your cart and orders go with it."
      >
        <Button busy={leaving && 'Logging out…'} onClick={leave}>
          Log out
        </Button>
        <Button kind="quiet" autoFocus onClick={() => setAsking(false)}>
          Stay
        </Button>
      </Notice>
    </div>
  )
}
