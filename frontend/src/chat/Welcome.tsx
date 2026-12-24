// The empty chat: what to do here, and a few ways to start.
import { Logo } from '../parts.tsx'
import type { Profile } from '../types.ts'
import { useWide } from '../useWide.ts'
import { ideas } from './ideas.ts'

export default function Welcome({ greeting }: { greeting: string }) {
  const wide = useWide()
  return (
    <div className="hello">
      <Logo size={wide ? 84 : 64} />
      <h2>{greeting}</h2>
      <p>Say it your way: English, Hinglish or Hindi.</p>
    </div>
  )
}

type IdeasProps = { profile: Profile; hasOrdered: boolean; onTap: (idea: string) => void }

export function Ideas({ profile, hasOrdered, onTap }: IdeasProps) {
  return (
    <div className="ideas" role="group" aria-label="Ideas">
      {ideas(profile, hasOrdered).map((idea) => (
        <button key={idea} type="button" className="try" onClick={() => onTap(idea)}>
          {idea}
        </button>
      ))}
    </div>
  )
}
