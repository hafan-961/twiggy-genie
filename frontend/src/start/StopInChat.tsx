// What was only said in the chat, taken back: "No dairy" or "Veg in this chat". Genie is told in
// words, so the chat shows what changed, and typing the same works too.
import { Button, Dialog } from '../parts.tsx'
import { ruleName, type ChatRule } from './chatRules.ts'

type Props = {
  rule: ChatRule | null // null: closed
  busy: boolean // Genie is still answering
  onStop: (rule: ChatRule) => void
  onClose: () => void
}

/** Asks first: one stray tap must not bring back what someone can't eat. */
export default function StopInChat({ rule, busy, onStop, onClose }: Props) {
  const name = rule ? ruleName(rule).toLowerCase() : ''
  const title = `Remove “${name}”?`
  const text = 'Those dishes will show up in this chat again. Your profile stays as it is.'
  return (
    <Dialog open={rule !== null} onClose={onClose} label={`${title} ${text}`} className="sure">
      {rule && (
        <div>
          <h2>{title}</h2>
          <p>{text}</p>
          <Button kind="main" onClick={onClose}>
            Keep it
          </Button>
          <Button
            disabled={busy}
            onClick={() => {
              onClose()
              onStop(rule)
            }}
          >
            Remove it
          </Button>
        </div>
      )}
    </Dialog>
  )
}
