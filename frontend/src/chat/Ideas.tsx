// The empty chat: a few ways to start.
import type { Profile } from '../types.ts'
import { ideas } from './ideas.ts'

type IdeasProps = { profile: Profile; hasOrdered: boolean; onTap: (idea: string) => void }

export default function Ideas({ profile, hasOrdered, onTap }: IdeasProps) {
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
