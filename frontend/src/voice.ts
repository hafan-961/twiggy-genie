import { useEffect, useRef, useState } from 'react'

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
  function stop() {
    const recognition = current.current
    current.current = null
    recognition?.abort()
    setListening(false)
  }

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

/** Reads a reply aloud, each line in Hindi if it is written in Hindi letters. */
export function speak(text: string) {
  if (!('speechSynthesis' in window)) return
  window.speechSynthesis.cancel()
  // Line by line, because Chrome can go silent in the middle of a long text.
  for (const line of text.split('\n').filter((line) => line.trim())) {
    const words = line.replace(/Rs (\d+)/g, '$1 rupees').replace(/(\d) x /g, '$1 ')
    const speech = new SpeechSynthesisUtterance(words)
    speech.lang = /[\u0900-\u097f]/.test(line) ? 'hi-IN' : 'en-IN'
    window.speechSynthesis.speak(speech)
  }
}

export function stopSpeaking() {
  if ('speechSynthesis' in window) window.speechSynthesis.cancel()
}
