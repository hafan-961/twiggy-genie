// Genie's words, one after the other. The text is all there from the start, so nothing jumps and a
// screen reader reads it as one. Code has checked it before it gets here: a claim that isn't true
// must never show up, not even for a moment.
import { pace, wordsOf } from './pace.ts'

type Props = { text: string; live: boolean; after: number }

export default function Typed({ text, live, after }: Props) {
  if (!live) return text
  const words = wordsOf(text)
  return words.map((word, index) => (
    <span
      key={index}
      className="word"
      style={{ animationDelay: `${Math.round(after + index * pace(words.length))}ms` }}
    >
      {word}
    </span>
  ))
}
