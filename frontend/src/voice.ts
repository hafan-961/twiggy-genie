import { useCallback, useEffect, useRef, useState } from 'react'
import type { Language } from './types.ts'

// Speech in and out, as far as the browser offers it. Listening works in Chrome, Edge and Safari.

export const LANGUAGES = [
  { code: 'en-IN', label: 'English / Hinglish' },
  { code: 'hi-IN', label: 'हिंदी' },
]

// TypeScript doesn't know this one yet: browsers still name it differently.
type Recognition = {
  lang: string
  interimResults: boolean
  start: () => void
  abort: () => void
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
}
type Browser = Record<
  'SpeechRecognition' | 'webkitSpeechRecognition',
  (new () => Recognition) | undefined
>

const { SpeechRecognition, webkitSpeechRecognition } = window as unknown as Browser
const Listener = SpeechRecognition ?? webkitSpeechRecognition
export const canListen = Listener !== undefined

export const NOTHING_HEARD = "I didn't hear anything. Tap the microphone and try again."
const PROBLEMS: Record<string, string> = {
  'not-allowed': 'Allow the microphone for this page to talk to Genie.',
  'audio-capture': "I can't find a microphone.",
  'no-speech': NOTHING_HEARD,
  network: 'Voice needs an internet connection.',
}

/** Listens for one message. `onWords` gets the words so far, `onDone` the whole message. */
export function useListening(onWords: (text: string) => void, onDone: (text: string) => void) {
  const [listening, setListening] = useState(false)
  const [problem, setProblem] = useState('')
  const current = useRef<Recognition | null>(null)

  // Forgets the recognition before ending it, so that whatever it still reports is ignored.
  const stop = useCallback(() => {
    const recognition = current.current
    current.current = null
    recognition?.abort()
    setListening(false)
  }, [])

  useEffect(
    () => () => {
      const recognition = current.current
      current.current = null
      recognition?.abort()
    },
    [],
  )

  const words = useRef({ onWords, onDone })
  useEffect(() => {
    words.current = { onWords, onDone }
  })

  const start = useCallback((language: string) => {
    if (!Listener) return
    stopSpeaking() // or the microphone hears Genie
    let heard = ''
    const recognition = new Listener()
    recognition.lang = language
    recognition.interimResults = true
    recognition.onresult = (event) => {
      if (current.current !== recognition) return
      heard = Array.from(event.results, (result) => result[0].transcript).join('')
      words.current.onWords(heard)
    }
    recognition.onerror = (event) => {
      if (current.current !== recognition) return
      heard = ''
      setProblem(PROBLEMS[event.error] ?? "Voice didn't work.")
    }
    recognition.onend = () => {
      if (current.current !== recognition) return
      current.current = null
      setListening(false)
      if (heard.trim()) words.current.onDone(heard.trim())
    }
    current.current = recognition
    setProblem('')
    setListening(true)
    recognition.start()
  }, [])

  return { listening, problem, start, stop }
}

// --- reading a reply aloud, line by line ---

/** Line `index` begins, and takes about this long. */
type OnLine = (index: number, seconds: number) => void
// The reply being read. Its lines are kept here because Chrome forgets them otherwise, and then
// never says that they ended.
type Reading = { lines: SpeechSynthesisUtterance[]; watch: number; onEnd: () => void }
let reading: Reading | null = null

// --- a human voice, from our server ---

export type Offer = { hear: boolean; speak: boolean }
let offer: Offer = { hear: false, speak: false }
let sound: AudioContext | null = null
let playing = 0 // the number of the latest reply. What an older one still does is ignored
let clip: AudioBufferSourceNode | null = null

/** Asks what the server can do for us. Call it right after a tap, or Safari allows no sound. */
export async function prepareVoice(): Promise<Offer> {
  sound ??= new AudioContext()
  void sound.resume()
  try {
    const response = await fetch('/api/voice')
    if (response.ok) offer = await response.json()
  } catch {
    // Then the browser does it all.
  }
  return offer
}

/** The browser takes the sound of a page out of what the microphone hears, but not its own voices. */
export const canBeInterrupted = () => offer.speak

/** Reads a reply aloud, in a human voice if there is one. All lines are asked for at once, and the first is
 * heard as soon as it is here. `language`: not there for English. Calls `onEnd` once: after the last word, when it is stopped, or when
 * nothing works. */
export function speak(
  lines: string[],
  language: Language | undefined,
  onEnd: () => void,
  onLine: OnLine = () => {},
) {
  stopSpeaking()
  if (!offer.speak || !sound) return readByBrowser(lines, language, 0, onEnd, onLine)
  const mine = ++playing
  const player = sound
  void player.resume()
  reading = { lines: [], watch: 0, onEnd }
  const code = language ? 'hi' : 'en' // the Hindi voice reads English letters too
  const clips = lines.map((line) => load(player, line, code))
  for (const each of clips) each.catch(() => {}) // it is dealt with when its turn comes
  const readAll = async () => {
    for (const [index, each] of clips.entries()) {
      const loaded = await each.catch(() => null)
      if (mine !== playing) return
      if (!loaded) {
        offer = { ...offer, speak: false } // until the next time it is asked
        reading = null
        return readByBrowser(lines.slice(index), language, index, onEnd, onLine)
      }
      await play(player, loaded, (seconds) => mine === playing && onLine(index, seconds))
      if (mine !== playing) return
    }
    stopSpeaking()
  }
  void readAll()
}

async function load(player: AudioContext, text: string, language: string) {
  const response = await fetch('/api/voice/say', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, language }),
  })
  if (!response.ok) throw new Error()
  return player.decodeAudioData(await response.arrayBuffer())
}

const QUIET = 0.01 // of 1
const BREATH = 0.18 // seconds between two lines

/** Without the silence around it, which would add up over the lines. */
function play(player: AudioContext, loaded: AudioBuffer, onStart: (seconds: number) => void) {
  const samples = loaded.getChannelData(0)
  const from = Math.max(samples.findIndex((sample) => Math.abs(sample) > QUIET), 0)
  const to = samples.findLastIndex((sample) => Math.abs(sample) > QUIET) + 1 || samples.length
  const seconds = (to - from) / loaded.sampleRate
  return new Promise<void>((done) => {
    const source = player.createBufferSource()
    clip = source
    source.buffer = loaded
    source.connect(player.destination)
    source.onended = () => done()
    source.start(0, from / loaded.sampleRate, seconds + BREATH)
    // Bluetooth headphones play it a little later.
    window.setTimeout(() => onStart(seconds), (player.outputLatency || 0) * 1000)
  })
}

const LETTERS_A_SECOND = 13 // about, to guess how long the browser takes

/** Reads with the voices of the device, Hindi and Hinglish with a Hindi one. `first`: the number of
 * the first of these lines. Calls `onEnd` once: after the last line, when it is stopped, or when the browser fails. */
function readByBrowser(
  texts: string[],
  language: Language | undefined,
  first: number,
  onEnd: () => void,
  onLine: OnLine,
) {
  if (!('speechSynthesis' in window) || !texts.length) return onEnd()
  const voice = window.speechSynthesis
  const since = Date.now()
  let started = false
  // Line by line, because Chrome can go silent in the middle of a long text.
  const lines = texts.map((line, index) => {
    const speech = new SpeechSynthesisUtterance(line)
    speech.lang = language ? 'hi-IN' : 'en-IN'
    speech.onstart = () => {
      started = true
      if (reading?.lines.includes(speech)) onLine(first + index, line.length / LETTERS_A_SECOND)
    }
    // A line of an older reading may still report. Only the last line of this one counts.
    speech.onend = speech.onerror = () => {
      if (reading?.lines.at(-1) === speech) stopSpeaking()
    }
    return speech
  })
  // Some browsers never say that they are done, and one without voices may never start.
  const check = () => {
    const silent = !voice.speaking && !voice.pending
    if (silent || (!started && Date.now() - since > 5000)) stopSpeaking()
  }
  reading = { lines, watch: window.setInterval(check, 1000), onEnd }
  for (const speech of lines) voice.speak(speech)
  check()
}

export function stopSpeaking() {
  const stopped = reading
  reading = null // first, because some browsers report the end while they cancel
  playing++
  clip?.stop()
  clip = null
  if ('speechSynthesis' in window) window.speechSynthesis.cancel()
  if (!stopped) return
  window.clearInterval(stopped.watch)
  stopped.onEnd()
}
