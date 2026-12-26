// In place of the message box, while you talk with Genie.
import { useEffect, useRef } from 'react'
import { Button } from '../parts.tsx'
import type { TalkControl } from '../talk/useTalk.ts'

export default function TalkBar({ talk }: { talk: TalkControl }) {
  const { step, words, canInterrupt, stop } = talk
  const button = useRef<HTMLDivElement>(null)
  useEffect(() => {
    button.current?.querySelector('button')?.focus({ preventScroll: true })
  }, [])
  const says = {
    off: '',
    starting: 'Getting ready…',
    listening: 'Listening…',
    hearing: words || 'I hear you…',
    thinking: 'Thinking…',
    speaking: canInterrupt ? 'Just talk to interrupt' : 'Genie is speaking…',
  }[step]
  return (
    <div className={`box talking ${step}`}>
      <span className="wave" aria-hidden="true">
        {[10, 20, 28, 16, 24, 12].map((height) => (
          <i key={height} style={{ height }} />
        ))}
      </span>
      <p role="status">{says}</p>
      <div ref={button}>
        <Button onClick={stop}>Stop</Button>
      </div>
    </div>
  )
}
