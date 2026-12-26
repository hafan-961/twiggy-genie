// What Genie asks before anything is said: another question each time you come here.
import { useState } from 'react'

// `name`: ", Asha", or nothing if we don't know it.
const QUESTIONS: ((name: string) => string)[] = [
  (name) => `What are you hungry for${name}?`,
  (name) => `What's the craving today${name}?`,
  (name) => `What shall we eat${name}?`,
  (name) => `Spicy, sweet or both${name}?`,
  (name) => `What sounds good${name}?`,
  (name) => `Your wish is my dish${name}!`,
  (name) => `Feeling peckish${name}?`,
  (name) => `What's your tummy saying${name}?`,
  (name) => `Biryani mood or dosa mood${name}?`,
  (name) => `Ready for something tasty${name}?`,
]
const KEY = 'twiggy-question'

/** Any but the last one. */
function next() {
  let last = -1
  try {
    last = Number(localStorage.getItem(KEY) ?? -1)
  } catch {
    // Then the same one may come twice.
  }
  const others = QUESTIONS.map((_, index) => index).filter((index) => index !== last)
  const chosen = others[Math.floor(Math.random() * others.length)]
  try {
    localStorage.setItem(KEY, String(chosen))
  } catch {
    // As above.
  }
  return chosen
}

export default function Question({ name }: { name: string }) {
  const [chosen] = useState(next)
  return QUESTIONS[chosen](name && `, ${name}`)
}
