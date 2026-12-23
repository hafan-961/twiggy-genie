import { useEffect, useState } from 'react'
import { api } from './api.ts'
import Auth from './Auth.tsx'
import Cart from './Cart.tsx'
import Chat from './Chat.tsx'
import { ALLERGENS, DIETS } from './options.ts'
import Profile from './Profile.tsx'
import type { Profile as ProfileData } from './types.ts'

export default function App() {
  // undefined: still checking. null: signed out.
  const [profile, setProfile] = useState<ProfileData | null | undefined>(undefined)
  const [page, setPage] = useState('chat')
  const [cartVersion, setCartVersion] = useState(0)
  const cartChanged = () => setCartVersion((v) => v + 1)

  useEffect(() => {
    api<ProfileData>('/profile')
      .then(setProfile)
      .catch(() => setProfile(null))
  }, [])

  if (profile === undefined) return <p className="p-10 text-center">Loading…</p>
  if (profile === null) return <Auth onSignedIn={setProfile} />

  async function logOut() {
    await api('/auth/logout', { method: 'POST' })
    setProfile(null)
    setPage('chat')
  }

  const diet = DIETS.find(([id]) => id === profile.diet)?.[1]
  const avoided = ALLERGENS.filter(([id]) => profile.allergens.includes(id)).map(([, name]) => name)

  const tab = (id: string, label: string) => (
    <button
      className={`button-quiet ${page === id ? 'border-orange-500 text-orange-700' : ''}`}
      onClick={() => setPage(id)}
    >
      {label}
    </button>
  )

  return (
    <div className="mx-auto max-w-5xl px-4 py-4">
      <header className="mb-4 flex items-center justify-between gap-2">
        <h1 className="text-xl font-bold text-orange-700">Twiggy Genie</h1>
        <nav className="flex gap-2">
          {tab('chat', 'Chat')}
          {tab('profile', 'Profile')}
          <button className="button-quiet" onClick={logOut}>
            Log out
          </button>
        </nav>
      </header>
      {page === 'chat' && (
        // Genie leaves out whatever doesn't fit this, so keep it in sight.
        <p className="mb-2 text-sm text-stone-600">
          Food for you: {diet}
          {avoided.length > 0 && `, no ${avoided.join(', ').toLowerCase()}`}, in {profile.city}.{' '}
          <button className="cursor-pointer text-orange-700 underline" onClick={() => setPage('profile')}>
            Change
          </button>
        </p>
      )}
      {/* Hidden rather than removed, so the chat survives a visit to the profile. */}
      <div className={page === 'chat' ? 'grid gap-4 md:grid-cols-[1fr_20rem]' : 'hidden'}>
        <Chat onCartChange={cartChanged} />
        <Cart version={cartVersion} />
      </div>
      {page === 'profile' && (
        <Profile
          profile={profile}
          onSaved={(saved) => {
            setProfile(saved)
            cartChanged()
          }}
        />
      )}
    </div>
  )
}
