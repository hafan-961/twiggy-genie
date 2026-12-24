// The message box: type, or speak.
import { useEffect, useState, type RefObject } from 'react'
import { Icon } from '../parts.tsx'
import { useWide } from '../useWide.ts'
import { canListen, LANGUAGES, useListening } from '../voice.ts'

const MOST = 1000 // letters in one message. The server reads no more.
const tiny = window.matchMedia('(max-width: 359px)')

type Props = {
  box: RefObject<HTMLTextAreaElement | null>
  /** Genie is answering. You can type on, but not send yet. */
  busy: boolean
  /** Nothing has been said yet. */
  empty: boolean
  /** Genie is reading a reply aloud. */
  speaking: boolean
  onHush: () => void
  onSend: (text: string, how: { spoken: boolean }) => void
}

export default function Composer({ box, busy, empty, speaking, onHush, onSend }: Props) {
  const wide = useWide()
  const [draft, setDraft] = useState('')
  const [language, setLanguage] = useState(navigator.language.startsWith('hi') ? 'hi-IN' : 'en-IN')
  const [tried, setTried] = useState(false) // to speak, since the last message
  const voice = useListening(setDraft, (text) => send(text, true))
  const { listening, stop } = voice
  const ready = !busy && draft.trim() !== ''

  // A bill button was tapped, or a new chat started: these words would end up in the wrong place.
  useEffect(() => stop, [stop, busy, empty])

  // Escape stops the reading from anywhere, but an open dialog needs it to close.
  useEffect(() => {
    if (!speaking) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !document.querySelector('dialog[open]')) onHush()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [speaking, onHush])

  function send(text: string, spoken: boolean) {
    stop() // or it would send the same words again when it ends
    setDraft('')
    setTried(false)
    onSend(text, { spoken })
  }

  function listen(language: string) {
    stop()
    setTried(true)
    voice.start(language)
  }

  // As much as fits on one line
  const phone = tiny.matches ? 'Ask for a dish' : 'Ask for a dish or a mood'
  const ask = wide ? 'Ask for a dish, a mood or a budget' : phone
  const reading = wide ? 'Genie is reading aloud' : 'Reading…'
  return (
    <div className="compose">
      <form
        className={`box ${listening ? 'live' : ''}`}
        onSubmit={(event) => {
          event.preventDefault()
          if (ready) send(draft, false)
          else box.current?.focus()
        }}
      >
        {/* The CSS writes the same text behind the box, which makes it as tall as its text. */}
        <div className="write" data-text={draft}>
          <textarea
            ref={box}
            rows={1}
            aria-label="Message to Genie"
            placeholder={listening ? 'Listening…' : speaking ? reading : ask}
            enterKeyHint="send"
            maxLength={MOST}
            readOnly={listening}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              // While composing, for example in Hindi, Enter only picks a word.
              if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
              event.preventDefault()
              if (ready) send(draft, false)
            }}
          />
        </div>
        {canListen && (wide || listening) && (
          <label className="lang">
            {language === 'hi-IN' ? 'हिं' : 'EN'}
            <Icon name="down" size={14} />
            <select
              aria-label="Voice language"
              value={language}
              onChange={(event) => {
                setLanguage(event.target.value)
                if (listening) listen(event.target.value)
              }}
            >
              {LANGUAGES.map(({ code, label }) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        )}
        {listening && (
          <>
            <span className="wave" aria-hidden="true">
              {[10, 20, 28, 16, 24, 12].map((height) => (
                <i key={height} style={{ height }} />
              ))}
            </span>
            <span className="line" />
          </>
        )}
        {/* One button for all three, so that it keeps the focus. */}
        {(canListen || speaking) && (
          <button
            type="button"
            className={listening || speaking ? 'btn' : 'icon-btn'}
            aria-label={listening ? 'Stop listening' : speaking ? 'Stop reading aloud' : 'Speak'}
            title={listening || speaking ? undefined : 'Speak'}
            aria-disabled={busy || undefined}
            onClick={() => {
              if (listening) stop()
              else if (speaking) onHush()
              else if (!busy) listen(language)
            }}
          >
            {speaking && (
              <span className="wave" aria-hidden="true">
                {[8, 16, 11].map((height) => (
                  <i key={height} style={{ height }} />
                ))}
              </span>
            )}
            {listening || speaking ? 'Stop' : <Icon name="mic" />}
          </button>
        )}
        {!listening && (
          <>
            {canListen && !speaking && <span className="line" />}
            <button className="send" aria-label="Send" title="Send" aria-disabled={!ready}>
              <Icon name="up" />
            </button>
          </>
        )}
      </form>
      {tried && voice.problem && (
        <p className="under" role="alert">
          {voice.problem}
        </p>
      )}
      {draft.length >= MOST && (
        <p className="under" role="alert">
          That's as much as I can read in one message.
        </p>
      )}
    </div>
  )
}
