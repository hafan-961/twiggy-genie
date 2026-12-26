// Genie's words, one after the other. The text is all there from the start, so nothing jumps and a
// screen reader reads it as one. Code has checked it before it gets here: a claim that isn't true
// must never show up, not even for a moment.
import type { Voiced } from '../talk/spoken.ts'
import { pace, wordsOf } from './pace.ts'

type Props = {
  text: string
  live: boolean
  after: number
  /** While Genie reads it aloud: each word shows when it is said. */
  voiced?: Voiced | null
  part: number
}

export default function Typed({ text, live, after, voiced, part }: Props) {
  if (!live && !voiced) return text
  const words = wordsOf(text)
  const delays = voiced ? withVoice(words, voiced, part) : null
  return words.map((word, index) => {
    const delay = delays ? delays[index] : after + index * pace(words.length)
    return (
      <span
        key={index}
        className={delay === null ? 'unsaid' : 'word'}
        style={delay === null ? undefined : { animationDelay: `${Math.round(delay)}ms` }}
      >
        {word}
      </span>
    )
  })
}

/** For each word, how long after the start of its line it is said. null: that line is still to come. */
function withVoice(words: string[], { lines, started }: Voiced, part: number) {
  const delays: (number | null)[] = words.map(() => 0)
  lines.forEach((line, index) => {
    if (line.part !== part || !line.words) return
    const [from, to] = line.words
    const letters = words.slice(from, to).join('').length
    let before = 0
    for (let word = from; word < to; word++) {
      const now = started[index]
      delays[word] = now ? (before / letters) * now.seconds * 1000 : null
      before += words[word].length
    }
  })
  return delays
}
