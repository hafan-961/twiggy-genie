import { useState, type FormEvent } from 'react'
import { api, errorText } from './api.ts'
import FoodFields from './FoodFields.tsx'
import type { Profile as ProfileData } from './types.ts'

type Props = { profile: ProfileData; onSaved: (profile: ProfileData) => void }

export default function Profile({ profile, onSaved }: Props) {
  const [form, setForm] = useState({ ...profile, default_budget: profile.default_budget ?? '' })
  const [note, setNote] = useState('')
  const [token, setToken] = useState('')

  async function save(event: FormEvent) {
    event.preventDefault()
    setNote('')
    const { diet, city, allergens, address } = form
    const default_budget = Number(form.default_budget) || null
    try {
      const saved = await api<ProfileData>('/profile', {
        method: 'PATCH',
        body: { diet, city, allergens, address, default_budget },
      })
      onSaved(saved)
      setNote('Saved.')
    } catch (problem) {
      setNote(errorText(problem))
    }
  }

  async function makeToken() {
    try {
      setToken((await api<{ token: string }>('/tokens', { method: 'POST' })).token)
    } catch (problem) {
      setNote(errorText(problem))
    }
  }

  return (
    <div className="mx-auto max-w-lg space-y-4">
      <form onSubmit={save} className="card space-y-3">
        <h2 className="font-semibold">Profile</h2>
        <p className="text-sm text-stone-500">{profile.email}</p>
        <FoodFields value={form} onChange={setForm} />
        <button className="button">Save</button>
        {note && <p className="text-sm text-stone-600">{note}</p>}
      </form>
      <section className="card space-y-3">
        <h2 className="font-semibold">Use Twiggy from your own assistant</h2>
        <p className="text-sm text-stone-600">
          Add the server <code>{window.location.origin}/mcp</code> to Claude, Cursor or MCP
          Inspector, with a token as the bearer token.
        </p>
        <button className="button-quiet" onClick={makeToken}>
          Create a token
        </button>
        {token && (
          <>
            <p className="rounded-lg bg-stone-100 p-2 font-mono text-sm break-all">{token}</p>
            <button className="button-quiet" onClick={() => navigator.clipboard.writeText(token)}>
              Copy
            </button>
            <p className="text-xs text-stone-500">
              It acts as you, so keep it private. It is shown only once.
            </p>
          </>
        )}
      </section>
    </div>
  )
}
