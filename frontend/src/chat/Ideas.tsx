// The empty chat: a few ways to start.
import type { Order, Profile } from '../types.ts'
import { ideas } from './ideas.ts'

type IdeasProps = {
  profile: Profile
  hasOrdered: boolean
  usual: Order | null
  onTap: (idea: string) => void
}

export default function Ideas({ profile, hasOrdered, usual, onTap }: IdeasProps) {
  return (
    <div className="ideas" role="group" aria-label="Ideas">
      {ideas(profile, hasOrdered, usual).map((idea) => (
        <button key={idea} type="button" className="try" onClick={() => onTap(idea)}>
          {idea}
        </button>
      ))}
    </div>
  )
}
