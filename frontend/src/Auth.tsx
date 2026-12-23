import { useState, type ChangeEvent, type FormEvent } from 'react'
import { api, errorText } from './api.ts'
import FoodFields from './FoodFields.tsx'
import type { Profile } from './types.ts'

const EMPTY = {
  email: '',
  password: '',
  diet: '', // they have to choose: a wrong guess would hide or offer the wrong food
  city: 'Bengaluru',
  allergens: [] as string[],
  address: '',
  default_budget: '',
}

export default function Auth({ onSignedIn }: { onSignedIn: (profile: Profile) => void }) {
  const [signingUp, setSigningUp] = useState(false)
  const [form, setForm] = useState(EMPTY)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (field: 'email' | 'password') => (event: ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [field]: event.target.value })

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    const login = { email: form.email, password: form.password }
    const signup = { ...form, default_budget: Number(form.default_budget) || null }
    try {
      const profile = await api<Profile>(signingUp ? '/auth/signup' : '/auth/login', {
        method: 'POST',
        body: signingUp ? signup : login,
      })
      onSignedIn(profile)
    } catch (problem) {
      setError(errorText(problem))
      setBusy(false)
    }
  }

  return (
    <main className="mx-auto max-w-md px-4 py-10">
      <h1 className="text-3xl font-bold text-orange-700">Twiggy Genie</h1>
      <p className="mt-1 text-stone-600">Order food by asking for it.</p>
      <form onSubmit={submit} className="card mt-6 space-y-3">
        <label className="block text-sm">
          Email
          <input className="input mt-1" type="email" required value={form.email} onChange={set('email')} />
        </label>
        <label className="block text-sm">
          Password{signingUp && ' (at least 8 characters)'}
          <input
            className="input mt-1"
            type="password"
            required
            minLength={8}
            value={form.password}
            onChange={set('password')}
          />
        </label>
        {signingUp && <FoodFields value={form} onChange={setForm} />}
        {error && <p className="text-sm text-red-700">{error}</p>}
        <button className="button w-full" disabled={busy}>
          {signingUp ? 'Create account' : 'Log in'}
        </button>
        <button
          type="button"
          className="w-full cursor-pointer text-sm text-orange-700 underline"
          onClick={() => setSigningUp(!signingUp)}
        >
          {signingUp ? 'I already have an account' : 'Create an account'}
        </button>
      </form>
    </main>
  )
}
