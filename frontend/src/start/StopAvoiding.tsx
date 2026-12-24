// "Stop avoiding soy?" One stray tap in the header must not switch an allergy off.
import { useState } from 'react'
import { api, problemOf } from '../api.ts'
import { Button, Dialog, Icon, Notice } from '../parts.tsx'
import type { Problem, Profile } from '../types.ts'
import { allergenName, isLabelled } from '../words.ts'
import { onlyByName } from './food.ts'

type Props = {
  allergen: string | null // null: closed
  onClose: () => void
  /** Done when the cart has been checked again. Until then the chip is still there. */
  onSaved: (profile: Profile) => Promise<void>
}

export default function StopAvoiding({ allergen, ...rest }: Props) {
  const name = allergenName(allergen ?? '')
  const title = `Stop avoiding ${name}?`
  const text = `Dishes with ${name} will show up again, here and in any assistant you connected.`
  return (
    // The label is what a screen reader says first. The focus starts on the first button.
    <Dialog open={allergen !== null} onClose={rest.onClose} label={`${title} ${text}`} className="sure">
      {allergen && (
        <div>
          <h2>{title}</h2>
          <p>{text}</p>
          {!isLabelled(allergen) && (
            <p className="unsure-note">
              <Icon name="unsure" size={18} />
              {onlyByName(name)}
            </p>
          )}
          <Answers allergen={allergen} name={name} {...rest} />
        </div>
      )}
    </Dialog>
  )
}

function Answers({ allergen, name, onClose, onSaved }: Props & { name: string }) {
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)

  async function stop() {
    setBusy(true)
    setProblem(null)
    try {
      // Another tab may have added an allergy since, and that one has to stay.
      const { allergens } = await api<Profile>('/profile')
      const body = { allergens: allergens.filter((each) => each !== allergen) }
      await onSaved(await api<Profile>('/profile', { method: 'PATCH', body }))
      onClose()
    } catch (error) {
      setProblem(problemOf(error))
      setBusy(false)
    }
  }

  return (
    <>
      {problem && (
        <div role="alert">
          <Notice {...problem} />
        </div>
      )}
      <Button kind="main" disabled={busy} onClick={onClose}>
        Keep avoiding {name}
      </Button>
      <Button busy={busy && 'Saving…'} onClick={stop}>
        Stop avoiding {name}
      </Button>
    </>
  )
}
