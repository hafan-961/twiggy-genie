// Beside the login: a wish is typed in huge letters, and the tiffin of the logo brings the dish that
// fits it. play.ts moves it all, tiffin.ts and steam.ts draw it, wishes.json says what is wished for.
import { useEffect, useRef, useState, useSyncExternalStore, type RefObject } from 'react'
import { play, type Play } from './play.ts'
import { BACK, FRONT } from './tiffin.ts'

const calm = window.matchMedia('(prefers-reduced-motion: reduce)')
const useCalm = () =>
  useSyncExternalStore(
    (changed) => {
      calm.addEventListener('change', changed)
      return () => calm.removeEventListener('change', changed)
    },
    () => calm.matches,
  )

type Props = {
  /** The whole page. The login on it takes on the colour of the background. */
  page: RefObject<HTMLElement | null>
}

export default function Wishes({ page }: Props) {
  const section = useRef<HTMLElement>(null)
  const show = useRef<Play>(null)
  const [paused, setPaused] = useState(false)
  const still = useCalm()

  useEffect(() => {
    if (!section.current || !page.current) return
    const playing = play(section.current, page.current)
    show.current = playing
    return playing.end
  }, [page])
  useEffect(() => show.current?.pause(paused), [paused])

  // What play.ts changes has no props for it here, so React leaves it alone.
  return (
    <section ref={section} className="wishes" aria-label="What you can say to Genie">
      <div className="sun" />
      <div className="board" />
      <Drawing svg={BACK} />
      <canvas aria-hidden="true" />
      <div className="dish" />
      <canvas aria-hidden="true" />
      <Drawing svg={FRONT} />
      <p className="say" aria-hidden="true">
        <b />
        <i />
      </p>
      <p className="found" aria-hidden="true">
        <b />
        <span />
      </p>
      <p role="status" className="sr-only" />
      <button
        type="button"
        className="rub"
        aria-label="Rub the tiffin for the next wish"
        onClick={() => show.current?.next()}
      />
      {/* Without movement there is nothing to pause. */}
      {!still && (
        <button
          type="button"
          className="pause"
          aria-label={paused ? 'Play' : 'Pause'}
          onClick={() => setPaused(!paused)}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d={paused ? 'M8 4.500v15l12-7.500z' : 'M6 4.500h4.500v15H6zM13.500 4.500H18v15h-4.500z'} />
          </svg>
        </button>
      )}
    </section>
  )
}

const Drawing = ({ svg }: { svg: string }) => (
  <svg
    className="tiffin"
    width="400"
    height="560"
    viewBox="0 0 400 560"
    aria-hidden="true"
    dangerouslySetInnerHTML={{ __html: svg }}
  />
)
