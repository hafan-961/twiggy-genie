import { useCallback, useEffect, useRef, useState } from 'react'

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

const PROBLEMS: Record<string, string> = {
  'not-allowed': 'Allow the microphone for this page to talk to Genie.',
  'audio-capture': "I can't find a microphone.",
  'no-speech': "I didn't hear anything. Tap the microphone and try again.",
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

  function start(language: string) {
    if (!Listener) return
    stopSpeaking() // or the microphone hears Genie
    let heard = ''
    const recognition = new Listener()
    recognition.lang = language
    recognition.interimResults = true
    recognition.onresult = (event) => {
      if (current.current !== recognition) return
      heard = Array.from(event.results, (result) => result[0].transcript).join('')
      onWords(heard)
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
      if (heard.trim()) onDone(heard.trim())
    }
    current.current = recognition
    setProblem('')
    setListening(true)
    recognition.start()
  }

  return { listening, problem, start, stop }
}

// The reply being read. Its lines are kept here because Chrome forgets them otherwise, and then
// never says that they ended.
type Reading = { lines: SpeechSynthesisUtterance[]; watch: number; onEnd: () => void }
let reading: Reading | null = null

/** Reads a reply aloud, each line in Hindi if it is written in Hindi letters. Calls `onEnd` once:
 * after the last line, when it is stopped, or when the browser fails. */
export function speak(text: string, onEnd: () => void) {
  stopSpeaking()
  if (!('speechSynthesis' in window)) return onEnd()
  const voice = window.speechSynthesis
  const since = Date.now()
  let started = false
  // Line by line, because Chrome can go silent in the middle of a long text.
  const lines = text
    .split('\n')
    .filter((line) => line.trim())
    .map((line) => {
      const words = line.replace(/Rs (\d+)/g, '$1 rupees').replace(/(\d) x /g, '$1 ')
      const speech = new SpeechSynthesisUtterance(words)
      speech.lang = /[\u0900-\u097f]/.test(line) ? 'hi-IN' : 'en-IN'
      speech.onstart = () => {
        started = true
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
  if ('speechSynthesis' in window) window.speechSynthesis.cancel()
  if (!stopped) return
  window.clearInterval(stopped.watch)
  stopped.onEnd()
}
