// How fast Genie's words come.
const WORD = 45 // ms
const LONGEST = 1400 // for all of a text

export const wordsOf = (text: string) => text.split(/(?<=\s)/)
export const pace = (words: number) => Math.min(WORD, LONGEST / words)

/** How long a text takes, for what comes after it. */
export function pause(text: string) {
  const words = text ? wordsOf(text).length : 0
  return words && words * pace(words)
}
