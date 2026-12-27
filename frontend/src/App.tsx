import { useEffect, useState } from 'react'
import { api, ApiError, problemOf, whenSignedOut } from './api.ts'
import { Diet } from './food/placePhotos.ts'
import JoinPage from './group/JoinPage.tsx'
import Ordering from './Ordering.tsx'
import { Button, Logo, Notice } from './parts.tsx'
import Start from './start/Start.tsx'
import type { Problem, Profile } from './types.ts'
import { useRoute } from './useRoute.ts'

export default function App() {
  // undefined: still checking. null: signed out.
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [note, setNote] = useState('') // why they see the start screen again

  const check = () => {
    api<Profile>('/profile')
      .then(setProfile)
      .catch((error) => {
        if (error instanceof ApiError && error.status === 401) setProfile(null)
        else setProblem(problemOf(error))
      })
  }
  // A friend's link works with or without an account, and never touches one's own cart.
  const [page, link] = useRoute()
  const joining = page === 'join'
  useEffect(() => {
    if (!joining) check()
  }, [joining])

  const signedIn = Boolean(profile)
  useEffect(() => {
    whenSignedOut(
      signedIn
        ? () => {
            setNote("You've been logged out. Log in to go on.")
            setProfile(null)
          }
        : null,
    )
  }, [signedIn])

  async function logOut() {
    await api('/auth/logout', { method: 'POST' }).catch(() => {})
    setNote('')
    setProfile(null)
  }

  if (joining) return <JoinPage key={link} link={link ?? ''} />

  if (problem) {
    return (
      <main className="waiting">
        <Notice {...problem}>
          <Button
            onClick={() => {
              setProblem(null)
              check()
            }}
          >
            Try again
          </Button>
        </Notice>
      </main>
    )
  }
  if (profile === undefined) {
    return (
      <main className="waiting" aria-busy="true">
        <Logo size={72} steaming />
        <p className="sr-only" role="status">
          Loading
        </p>
      </main>
    )
  }
  if (profile === null) return <Start note={note} onSignedIn={setProfile} />
  return (
    <Diet value={profile.diet}>
      <Ordering key={profile.id} profile={profile} onSaved={setProfile} onLogOut={logOut} />
    </Diet>
  )
}
