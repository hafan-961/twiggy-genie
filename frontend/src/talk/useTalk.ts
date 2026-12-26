// Talking with Genie without touching anything: listen, answer, listen again. What was said goes
// through the same chat as a typed message. Whisper on our server listens. Without it the browser
// does, and then Genie can't be interrupted, because it would hear itself.
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChatControl } from '../useChat.ts'
import {
  canBeInterrupted,
  canListen,
  NOTHING_HEARD,
  prepareVoice,
  useListening,
  type Offer,
} from '../voice.ts'
import { Hearing, wav } from './hearing.ts'

const QUIET_SECONDS = 30 // and it stops listening by itself
const BYE =
  /^[^\p{L}]*(?:(?:ok|okay|genie|thanks|thank you)[^\p{L}]+)*(?:stop(?: listening)?|bye(?: bye)?|goodbye|that's all|that is all|बस|बस करो|बाय|अलविदा)[^\p{L}]*$/iu
const YES = /^\W*(?:yes|yeah|yep|yup|ok|okay|sure|confirm|place|order|go ahead|haan|haa|ha|han)\b|^[^\p{L}]*(?:हाँ|हां|जी|यस|ठीक|ओके|बिल्कुल|ऑर्डर|कन्फर्म|कर दो)/iu

export type Step = 'off' | 'starting' | 'listening' | 'hearing' | 'thinking' | 'speaking'
export type TalkControl = {
  step: Step
  problem: string
  /** What the browser has heard so far. Whisper only tells at the end. */
  words: string
  canInterrupt: boolean
  start: (language: string) => void
  stop: () => void
}

type Mic = { stream: MediaStream; sound: AudioContext }

export function useTalk(chat: ChatControl): TalkControl {
  const [on, setOn] = useState<'no' | 'starting' | 'whisper' | 'browser'>('no')
  const [hearing, setHearing] = useState(false)
  const [reading, setReading] = useState(false) // Whisper is writing it down
  const [problem, setProblem] = useState('')
  const [words, setWords] = useState('')
  const language = useRef('en-IN')
  const mic = useRef<Mic | null>(null)
  const session = useRef(0) // what an earlier one still reports is ignored
  const cut = useRef(false) // the reply was interrupted, so they may not have heard the total
  const now = useRef({ chat, reading })
  useEffect(() => {
    now.current = { chat, reading }
  })

  const close = useCallback(() => {
    mic.current?.stream.getTracks().forEach((track) => track.stop())
    void mic.current?.sound.close()
    mic.current = null
  }, [])

  const stop = useCallback(() => {
    session.current++
    close()
    now.current.chat.hush()
    setOn('no')
    setHearing(false)
    setReading(false)
    setWords('')
  }, [close])

  const heard = useCallback(
    (text: string) => {
      const { chat } = now.current
      setWords('')
      if (!text.trim() || chat.busy) return
      if (BYE.test(text)) return stop()
      // A yes costs money. So it only counts after the whole total was read out.
      if (chat.waiting && cut.current && YES.test(text)) {
        cut.current = false
        return chat.readAgain()
      }
      cut.current = false
      void chat.send(text, { spoken: true })
    },
    [stop],
  )

  const browser = useListening(setWords, heard)
  const { listening, start: listen, stop: unlisten } = browser

  function fail(why: string) {
    stop()
    setProblem(why)
  }

  async function start(chosen: string) {
    stop()
    const mine = ++session.current
    language.current = chosen
    cut.current = false
    setProblem('')
    setOn('starting')
    const sound = new AudioContext() // now, because Safari only allows it right after a tap
    const offer: Offer = await prepareVoice()
    if (mine !== session.current) return void sound.close()
    if (!offer.hear) {
      void sound.close()
      if (canListen) setOn('browser')
      else fail('This browser has no voice input. Chrome, Edge and Safari do.')
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      })
      mic.current = { stream, sound }
      if (mine !== session.current) return close()
      await sound.audioWorklet.addModule('/mic.js')
      await sound.resume()
      const node = new AudioWorkletNode(sound, 'mic', { numberOfOutputs: 0 })
      const ears = new Hearing(sound.sampleRate)
      node.port.onmessage = ({ data }) => {
        if (mine === session.current) onSound(ears, data as Float32Array, sound.sampleRate)
      }
      sound.createMediaStreamSource(stream).connect(node)
      setOn('whisper')
    } catch (error) {
      if (mine !== session.current) return
      const refused = error instanceof DOMException && error.name === 'NotAllowedError'
      fail(
        refused ? 'Allow the microphone for this page to talk to Genie.' : "I can't find a microphone.",
      )
    }
  }

  function onSound(ears: Hearing, samples: Float32Array, rate: number) {
    const { chat, reading } = now.current
    if (chat.busy || reading || (chat.speaking && !canBeInterrupted())) return ears.reset()
    const event = ears.feed(samples, chat.speaking)
    if (event?.type === 'start') {
      if (chat.speaking) {
        cut.current = true
        chat.hush()
      }
      setHearing(true)
    }
    if (event?.type === 'end') {
      setHearing(false)
      setReading(true)
      now.current.reading = true
      void write(event.samples, rate)
    }
  }

  /** Lets Whisper write it down. */
  async function write(samples: Float32Array, rate: number) {
    const mine = session.current
    const code = language.current.slice(0, 2)
    try {
      const response = await fetch(`/api/voice/hear?language=${code}`, {
        method: 'POST',
        headers: { 'Content-Type': 'audio/wav' },
        body: wav(samples, rate),
      })
      if (!response.ok) throw new Error()
      const { text }: { text: string } = await response.json()
      if (mine !== session.current) return
      // Whisper finds out the language by itself, but not from a single word such as "हाँ".
      if (text) language.current = /[\u0900-\u097f]/.test(text) ? 'hi-IN' : 'en-IN'
      setReading(false)
      heard(text)
    } catch {
      if (mine !== session.current) return
      setReading(false)
      close()
      if (canListen) {
        setOn('browser')
        setProblem('Please say that again.')
      } else {
        fail("Voice isn't available right now. You can type instead.")
      }
    }
  }

  const active = on !== 'no'
  const step: Step = !active
    ? 'off'
    : on === 'starting'
      ? 'starting'
      : chat.busy || reading || chat.voiced?.started.length === 0
      ? 'thinking'
      : chat.speaking
        ? 'speaking'
        : hearing || words
          ? 'hearing'
          : 'listening'

  // The browser hears one sentence at a time, so it's started again and again.
  const turn = step === 'listening' || step === 'hearing'
  const failed = browser.problem && browser.problem !== NOTHING_HEARD
  useEffect(() => {
    if (on !== 'browser' || !turn || listening || failed) return
    const soon = setTimeout(() => listen(language.current), 250)
    return () => clearTimeout(soon)
  }, [on, turn, listening, failed, listen])
  useEffect(() => {
    if (on === 'browser' && !turn) unlisten()
  }, [on, turn, unlisten])

  useEffect(() => {
    if (step !== 'listening') return
    const bored = setTimeout(() => {
      stop()
      setProblem('It was quiet, so I stopped listening. Tap Talk to go on.')
    }, QUIET_SECONDS * 1000)
    return () => clearTimeout(bored)
  }, [step, stop])

  // Another tab or a locked phone: the microphone shouldn't stay on.
  useEffect(() => {
    if (!active) return
    const onHide = () => document.hidden && stop()
    document.addEventListener('visibilitychange', onHide)
    return () => document.removeEventListener('visibilitychange', onHide)
  }, [active, stop])
  useEffect(
    () => () => {
      session.current++
      close()
    },
    [close],
  )

  return {
    step: failed ? 'off' : step,
    problem: failed ? browser.problem : problem,
    words,
    canInterrupt: on === 'whisper' && canBeInterrupted(),
    start: (chosen) => void start(chosen),
    stop,
  }
}
