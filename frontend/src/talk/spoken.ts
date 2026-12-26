// A reply the way someone would say it: the lists are on the screen, so only what matters. Line by
// line, so that the first one can be heard while the others are still being made.
import { wordsOf } from '../chat/pace.ts'
import { HINDI } from '../hindi.ts'
import type { GenieMessage } from '../types.ts'
import { dishName, inWords, pretty } from '../words.ts'

const FEW = 3
const LONGEST = 550 // letters, of all lines. The server reads no more than 600 at once
const SHORT = 25 // letters. A line this short is said together with the next

/** Something to say, and which words on the screen appear with it. */
export type Line = {
  text: string
  part: number // of the message
  words?: [from: number, to: number] // of the text or heading of that part
}

/** Which of these lines are being said. The words on the screen keep in step with them. */
export type Voiced = {
  lines: Line[]
  started: { seconds: number }[] // as many as have begun
}

/** From which line on a part of the message shows. */
export function lineOf(lines: Line[], part: number) {
  const first = lines.findIndex((line) => line.part >= part)
  return first < 0 ? lines.length - 1 : first
}

const clean = (text: string, rupees = 'rupees') =>
  text
    .replace(/\p{Extended_Pictographic}|\u{fe0f}|\u{200d}/gu, '')
    .replace(/(?:₹|\bRs )([\d,]*\d)/g, (_, amount) => `${amount.replaceAll(',', '')} ${rupees}`)
    .replace(/(\d) x /g, '$1 ')
    .replace(/ \((Combo|Large|Regular|Special)\)/g, '')
    .replace(/["“”#]/g, '')
    .replace(/\s+/g, ' ')
    .trim()

/** A text of Genie's, sentence by sentence. */
function sentences(shown: string, part: number, rupees?: string): Line[] {
  const words = wordsOf(pretty(shown))
  const lines: Line[] = []
  let from = 0
  words.forEach((word, index) => {
    const last = index === words.length - 1
    const text = clean(words.slice(from, index + 1).join(''), rupees)
    if (!last && (text.length < SHORT || !/[.!?:।]\s+$|\n$/.test(word))) return
    if (text) lines.push({ text, part, words: [from, index + 1] })
    else if (lines.length) lines[lines.length - 1].words![1] = index + 1 // only an emoji
    from = index + 1
  })
  return lines
}

/** `text`: the whole reply. Only that has the total of an order. */
export function spoken(message: GenieMessage, text: string): Line[] {
  const own = message.language && HINDI[message.language] // instead of the English words
  const and = own?.and ?? 'and'
  const lines = message.parts.flatMap((part, index): Line[] => {
    const say = (words: string): Line => ({ text: clean(words, own?.rupees), part: index })
    if (part.kind === 'text') return sentences(part.text, index, own?.rupees)
    if (part.kind === 'bill') {
      if (own) {
        const found = text.match(own.total)
        const total = found ? own.itCosts(found[1], found[2]) : own.billReady
        return [...part.notes.map(say), say(`${total} ${own.sayYes}`)]
      }
      const found = text.match(/Total (Rs \d+), (about \d+ minutes)/)
      const total = found ? `That's ${found[1]} in total, ${found[2]}.` : 'Your bill is ready.'
      return [...part.notes.map(say), say(`${total} Say yes to order.`)]
    }
    if (part.kind === 'restaurants') {
      const open = part.list.restaurants.filter((place) => !place.closed)
      const names = open.slice(0, FEW).map((place) => place.name)
      const heading = part.list.heading
      if (!names.length) return sentences(heading, index, own?.rupees)
      const all: [number, number] = [0, wordsOf(pretty(heading)).length]
      return [
        {
          ...say(
            own?.found(open.length, inWords(names, and)) ??
              `I found ${open.length} restaurants, such as ${inWords(names, and)}.`,
          ),
          words: all,
        },
        say(own?.whichOne ?? 'Which one would you like?'),
      ]
    }
    const { heading, dishes } = part.list
    const kinds = new Set(dishes.map((dish) => dishName(dish.name).dish))
    const same = kinds.size === 1 && dishes.length > 1 // so it's the restaurants that differ
    const names = dishes.slice(0, FEW).map((dish) => {
      const what = same ? dish.restaurant_name : dishName(dish.name).dish
      return own?.price(what, dish.price) ?? `${what} for Rs ${dish.price}`
    })
    const more = dishes.length - names.length
    if (own) {
      const others = more > 0 ? `${own.others(more)} ` : ''
      return [
        ...sentences(heading, index, own.rupees),
        ...(names.length ? [say(`${inWords(names, and)}${message.language === 'Hindi' ? '।' : '.'}`)] : []),
        say(`${others}${dishes.length > 1 ? own.whichOne : own.thisOne}`),
      ]
    }
    const rest = more > 0 ? `And ${more} more on the screen. ` : ''
    const ask = dishes.length > 1 ? 'Which one would you like?' : 'Would you like it?'
    return [
      ...sentences(heading, index),
      ...(names.length ? [say(`${same ? 'From ' : ''}${inWords(names, and)}.`)] : []),
      say(rest + ask),
    ]
  })
  let letters = 0
  const fitting = lines.filter((line) => line.text && (letters += line.text.length) <= LONGEST)
  return fitting.length || !lines.length
    ? fitting
    : [{ ...lines[0], text: lines[0].text.slice(0, LONGEST) }]
}
