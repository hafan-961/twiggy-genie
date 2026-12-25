// The play on the login page: a wish is typed while the tiffin starts to shake, the lid flies off,
// the colour changes, and the steam carries out the dish that fits. Then the next wish.
import { colour } from './colour.ts'
import { clamp, mix, short, smooth } from './ease.ts'
import { drawPuff, drawSteam, movePuff, pathOf, puff, type Path, type Place, type Puff } from './steam.ts'
import { ENAMEL, FOOT, MIDDLE, tiffin } from './tiffin.ts'
import WISHES from './wishes.json'

type Wish = (typeof WISHES)[number]

const calm = window.matchMedia('(prefers-reduced-motion: reduce)')
/** The login lies under the drawing, and over its lowest edge. The same width as in the CSS. */
const stacked = window.matchMedia('(max-width: 799px)')
const OVERLAP = 24

const LETTER = 0.032 // seconds
const COMMA = 0.17
const HOLD = 7 // how long a dish stays
const GLIDE = 0.8 // from one colour to the next

/** shut: a wish is being typed. squash: about to burst. out: the dish is there. leave: it goes. */
type Phase = 'shut' | 'squash' | 'out' | 'leave'

/** Moves to `to` like something on a spring. */
type Spring = { x: number; speed: number; to: number; stiff: number; damp: number }
const spring = (x: number, stiff: number, damp: number): Spring => ({ x, speed: 0, to: x, stiff, damp })

export type Play = {
  /** The tiffin was pressed: go on to the dish, or to the next wish. */
  next: () => void
  pause: (on: boolean) => void
  end: () => void
}

/** Plays in `section`. `page` gets the colours, and the edge of the table (--edge), which both go on
 * behind the login beside it. */
export function play(section: HTMLElement, page: HTMLElement): Play {
  const find = <T extends HTMLElement>(selector: string) => section.querySelector(selector) as T
  const [sun, board, dish, say, found, rub, status] = [
    '.sun',
    '.board',
    '.dish',
    '.say',
    '.found',
    '.rub',
    '[role=status]',
  ].map((selector) => find(selector))
  const [typed, untyped] = say.children
  const [foundName, foundFrom] = [...found.children] as HTMLElement[]
  const canvases = [...section.querySelectorAll('canvas')]
  const moveTiffin = tiffin(section)
  const bar = document.querySelector<HTMLMetaElement>('meta[name=theme-color]')
  const barBefore = bar?.content ?? ''

  let place: Place
  let path: Path
  let pens: CanvasRenderingContext2D[] = []
  let puffs: Puff[] = []

  let phase: Phase = 'shut'
  let since = 0 // seconds in this phase
  let nr = 0 // the wish being said
  let letters = 0
  let wait = 0.5 // until the next letter
  let served: Wish | null = null
  let last = WISHES[WISHES.length - 1] // the one whose colour it comes from
  let pressed = false
  let paused = false
  let onScreen = true
  /** How far along the path the steam begins and ends, and how much the dish lies in it. */
  let steam = { from: 0, to: 0, around: 0 }
  let heat = 0

  const lidX = spring(0, 120, 11)
  const lidY = spring(0, 130, 10)
  const lidTurn = spring(0, 110, 9)
  const gap = spring(0, 210, 11)
  const tall = spring(1, 260, 13)
  const back = spring(0, 90, 12)
  const springs = [lidX, lidY, lidTurn, gap, tall, back]
  const lift = (open: boolean) => {
    lidX.to = open ? -132 * (place.wide ? 0.86 : 0.5) : 0
    lidY.to = open ? -72 : 0
    lidTurn.to = open ? -31 : 0
    back.to = open ? 1 : 0
  }

  // --- pictures: the first one at once, the others when it is there ---
  const pictures = new Map<string, HTMLImageElement>()
  function pictureOf({ picture }: Wish) {
    let image = pictures.get(picture)
    if (!image) {
      image = new Image()
      image.alt = ''
      image.draggable = false
      // Without movement nothing would put it in its place once its height is known.
      image.onload = () => {
        if (standsStill() && served?.picture === picture) rest()
      }
      image.src = `/wishes/${picture}.webp`
      pictures.set(picture, image)
    }
    return image
  }
  pictureOf(WISHES[0])
    .decode()
    .catch(() => {})
    .then(() => WISHES.forEach(pictureOf))

  // --- where everything goes: the wish on top, the tiffin at the left, its dish at the right, and
  // what was found on the table ---
  function fit() {
    const width = section.clientWidth || 1 // 0 while it is hidden
    const height = section.clientHeight || 1
    const wide = width >= 640
    const free = height - (stacked.matches ? OVERLAP : 0)
    // On a tall and narrow screen the picture keeps its shape, and the table gets deeper instead.
    const h = Math.min(free, width * 1.5)
    const top = (free - h) * 0.5
    const scale = Math.min(h * (wide ? 0.53 : 0.6), width * (wide ? 0.5 : 0.52)) / 500
    // Of the table. A whole number, so that its line goes on behind the bill without a step.
    const edge = Math.round(top + h * (wide ? 0.845 : 0.84))
    const ground = top + h * (wide ? 0.95 : 0.96)
    const size = Math.min(width * 0.4, wide ? height * 0.45 : h * 0.44)
    place = {
      width,
      height,
      wide,
      scale,
      size,
      tiffin: { x: width * 0.25 - MIDDLE * scale, y: ground - FOOT * scale },
      dish: { x: width * 0.72, y: edge - size * (wide ? 0.53 : 0.56) },
    }
    path = pathOf(place)
    const px = (style: Record<string, number>) =>
      Object.fromEntries(Object.entries(style).map(([name, value]) => [name, `${value}px`]))
    const round = size * 1.62
    const side = wide ? Math.max(24, width * 0.044) : 18
    Object.assign(board.style, px({ top: edge }))
    page.style.setProperty('--edge', `${edge}px`)
    Object.assign(
      sun.style,
      px({
        width: round,
        height: round,
        left: place.dish.x - round / 2,
        top: place.dish.y - round / 2,
      }),
    )
    Object.assign(
      say.style,
      px({ left: side, top: wide ? Math.max(22, height * 0.05) : 16, width: width - side * 2 }),
    )
    Object.assign(
      found.style,
      px({
        top: edge + h * (wide ? 0.037 : 0.019),
        fontSize: wide ? clamp(width * 0.0185, 14, 22) : 12.5,
      }),
    )
    foundName.style.fontSize = wide ? '1.42em' : '1.2em'
    Object.assign(
      rub.style,
      px({
        left: place.tiffin.x + 32 * scale,
        top: place.tiffin.y + 24 * scale,
        width: 336 * scale,
        height: (FOOT - 6) * scale,
      }),
    )
    // At least 1: on a page that is zoomed out, clearing would leave thin lines behind.
    const sharp = clamp(window.devicePixelRatio || 1, 1, 2)
    pens = canvases.map((canvas) => {
      canvas.width = width * sharp
      canvas.height = height * sharp
      const pen = canvas.getContext('2d') as CanvasRenderingContext2D
      pen.scale(sharp, sharp)
      return pen
    })
    if (served) dish.style.width = `${size * served.width}px`
    fitText()
  }

  /** What was found: under its dish, or further left where the name is long. */
  function placeFound() {
    const { wide, width, dish: spot, size } = place
    const under = wide ? spot.x - size * 0.5 : width * 0.5
    found.style.left = `${Math.min(under, width - found.offsetWidth - 12)}px`
  }

  /** The wish as large as it can be above the tiffin. */
  function fitWords() {
    const { wide, scale, width, height } = place
    const room = place.tiffin.y + (wide ? 6 : 4) * scale - say.offsetTop
    let size = Math.min(width * 0.135, height * 0.17)
    const tooBig = () => say.scrollWidth > say.clientWidth || say.offsetHeight > room
    say.style.fontSize = `${size}px`
    while (size > 18 && tooBig()) say.style.fontSize = `${--size}px`
  }
  const fitText = () => {
    fitWords()
    placeFound()
  }

  // --- the colours ---
  /** Everything has one hue, also while it changes: background, table, enamel and login. Only the
   * yellow, the cream and the food stay as they are. */
  const now = { hue: 0, light: 0 }
  function dye(hue: number, light: number) {
    if (Math.abs(hue - now.hue) < 0.05 && Math.abs(light - now.light) < 0.001) return
    Object.assign(now, { hue, light })
    const set = (on: HTMLElement, name: string, lightness: number, strength: number) =>
      on.style.setProperty(name, colour(lightness, strength, hue))
    const l = 0.4 + light
    set(page, '--back', l, 0.158 + light * 0.28)
    set(page, '--sun', l + 0.062, 0.172 + light * 0.25)
    set(page, '--table', 0.25 + light * 0.35, 0.1 + light * 0.2)
    set(page, '--rim', l + 0.2, 0.17)
    for (const [part, [lightness, strength]] of Object.entries(ENAMEL)) {
      set(section, `--enamel-${part}`, lightness, strength)
    }
    set(page, '--color-beet', 0.41, 0.158)
    set(page, '--color-beet-dark', 0.35, 0.14)
    set(page, '--color-beet-deep', 0.3, 0.125)
    set(page, '--color-beet-tint', 0.965, 0.018)
    set(page, '--color-edge', 0.63, 0.045)
  }
  /** The bar of the browser on a phone. */
  const dyeBar = () => {
    if (bar) bar.content = page.style.getPropertyValue('--back')
  }

  // --- what happens ---
  const go = (to: Phase) => {
    phase = to
    since = 0
  }
  /** The rest of the wish is there too, but not to be seen, so that no word ever jumps. */
  function write(upTo: number) {
    const { say: words } = WISHES[nr]
    letters = Math.min(upTo, words.length)
    typed.textContent = words.slice(0, letters)
    untyped.textContent = words.slice(letters)
    say.classList.toggle('typing', upTo <= words.length)
  }
  function begin(wish: number) {
    nr = wish % WISHES.length
    wait = 0.25
    write(0)
    fitWords()
  }
  function serve() {
    const wish = WISHES[nr]
    served = wish
    dish.replaceChildren(pictureOf(wish))
    dish.style.width = `${place.size * wish.width}px`
    dish.style.visibility = 'visible'
    foundName.textContent = wish.dish
    foundFrom.textContent = wish.restaurant
    found.style.opacity = '0'
    placeFound()
    if (pressed) tell(wish)
  }
  /** Only for whoever pressed: a page that keeps talking is in the way of logging in. */
  function tell(wish: Wish) {
    status.textContent = `“${wish.say}” ${wish.dish}, ${wish.restaurant}`
    pressed = false
  }
  /** Enough waiting: the wish is said at once and the tiffin opens, or the next wish begins. */
  function hurry() {
    if (phase === 'shut') {
      write(Infinity)
      go('squash')
      tall.to = 0.9
      heat = Math.max(heat, 0.8)
    } else if (phase === 'out') go('leave')
  }
  function open() {
    go('out')
    heat = 0
    tall.to = 1
    tall.speed = 5.5
    lift(true)
    lidY.speed = -480
    lidTurn.speed = -150
    gap.speed = 230
    steam = { from: 0, to: 0, around: 0 }
    serve()
    for (let i = 0; i < 7; i++) puffs.push(puff(place, 1.6))
  }

  /** While they fill in the form, nothing new begins. */
  function typing() {
    const at = document.activeElement
    return at !== null && at.matches('input, select') && page.contains(at)
  }

  function step(seconds: number) {
    since += seconds
    if (phase === 'shut') {
      const { say: words } = WISHES[nr]
      if (letters > 0 || !typing()) wait -= seconds
      while (wait <= 0 && phase === 'shut') {
        if (letters >= words.length) {
          hurry()
          break
        }
        write(letters + 1)
        if (letters === words.length) wait += 0.42
        else wait += /[,.]/.test(words[letters - 1]) ? COMMA : LETTER
      }
      // The tiffin listens: every letter makes it a little hotter.
      if (phase === 'shut') heat = Math.max(heat, 0.62 * (letters / words.length) ** 2)
    } else if (phase === 'squash' && since > 0.15) {
      open()
    } else if (phase === 'out') {
      steam.to = 1 - (1 - clamp(since / 1.5)) ** 2.4
      steam.around = smooth((since - 0.65) / 0.55)
      if (since > 1) gap.to = 0
      if (since > HOLD && !typing()) go('leave')
    } else if (phase === 'leave') {
      steam.from = clamp(since / 0.75) ** 1.5
      steam.around = 1 - smooth(since / 0.2)
      if (since > 0.28 && lidY.to) {
        lift(false)
        lidY.speed = 260
      }
      if (since > 0.8) {
        steam = { from: 0, to: 0, around: 0 }
        dish.style.visibility = 'hidden'
        go('shut')
        tall.speed = -2.2
        begin(nr + 1)
      }
    }
    if (phase !== 'squash') heat = Math.max(0, heat - seconds * 0.55)
    if (heat > 0.25 && Math.random() < heat * seconds * 22) puffs.push(puff(place, 0.7 + heat * 0.5))
    for (const it of springs) {
      // Two small steps are steadier than one.
      for (let half = 0; half < 2; half++) {
        it.speed += ((it.to - it.x) * it.stiff - it.speed * it.damp) * (seconds / 2)
        it.x += it.speed * (seconds / 2)
      }
    }
    for (const it of puffs) {
      it.age += seconds
      movePuff(it, place.scale, seconds)
    }
    puffs = puffs.filter((it) => it.age < it.life)
  }

  // --- how it looks right now ---
  function show(time: number) {
    const pose = { gap: gap.x, tall: tall.x, back: back.x, heat }
    const lid = { x: lidX.x, y: lidY.x, turn: lidTurn.x }
    moveTiffin({ ...pose, lid }, place.tiffin, place.scale, time)
    if (served) {
      // The colour glides to the next one while the lid is in the air.
      const part = phase === 'out' ? smooth(since / GLIDE) : 1
      dye(mix(last.hue, served.hue, part), mix(last.light, served.light, part))
      if (part === 1 && last !== served) {
        last = served
        dyeBar()
      }
      let seen = 0
      if (phase === 'out') seen = smooth((since - 0.9) / 0.3)
      if (phase === 'leave') seen = 1 - smooth(since / 0.25)
      found.style.opacity = String(seen)
      showDish(served, time)
    }
    for (const pen of pens) pen.clearRect(0, 0, place.width, place.height)
    drawSteam(pens, path, place, steam, time)
    for (const it of puffs) drawPuff(pens[1], it, place.scale)
  }

  /** It rides at the head of the steam until its place, and leaves the way it was going. */
  function showDish(wish: Wish, time: number) {
    const { points, atDish } = path
    const { dish: spot, size, width, height } = place
    const parts = points.length - 1
    const on = Math.min(steam.to, atDish) * parts
    const i = Math.min(Math.floor(on), parts - 1)
    const [a, b] = [points[i], points[i + 1]]
    const home = smooth((steam.to - atDish * 0.45) / (atDish * 0.5))
    let x = mix(mix(a.x, b.x, on - i), spot.x, home)
    let y = mix(mix(a.y, b.y, on - i) - size * 0.2, spot.y, home) + Math.sin(time * 1.5) * 6 * home
    let turn = mix(-34, -4, home) + Math.sin(time * 1.1) * 1.6
    let big = mix(0.16, 1, smooth(steam.to / (atDish * 1.02)))
    if (phase === 'leave') {
      const away = clamp(since / 0.62)
      x += width * 0.62 * away ** 2.2
      y -= height * 0.12 * away ** 2
      turn += 40 * away
      big *= 1 - 0.3 * away
    }
    const { naturalWidth, naturalHeight } = pictureOf(wish)
    const w = size * wish.width
    const h = w * (naturalHeight / naturalWidth || 0.8) // not there yet: about as high as most
    dish.style.transform = `translate(${short(x - w / 2)}px, ${short(y - h / 2)}px) rotate(${short(turn)}deg) scale(${big.toFixed(3)})`
  }

  // --- the loop ---
  let frame = 0
  let before = 0
  let clock = 0
  const standsStill = () => calm.matches || paused
  function run(time: number) {
    const seconds = clamp((time - before) / 1000, 0, 0.04)
    before = time
    clock += seconds
    step(seconds)
    show(clock)
    frame = requestAnimationFrame(run)
  }
  /** The whole wish, the tiffin open, its dish there, and nothing that moves. */
  function rest() {
    lift(true)
    gap.to = 0
    tall.to = 1
    for (const it of springs) {
      it.x = it.to
      it.speed = 0
    }
    phase = 'out'
    since = 3
    steam = { from: 0, to: 1, around: 1 }
    heat = 0
    puffs = []
    write(Infinity)
    serve()
    show(2.2)
  }
  /** Goes on, stands still, or stops where nobody would see it. */
  function start() {
    cancelAnimationFrame(frame)
    if (standsStill()) rest()
    else if (onScreen && !document.hidden) {
      before = performance.now()
      frame = requestAnimationFrame(run)
    }
  }

  function next() {
    pressed = true
    if (standsStill()) {
      begin(nr + 1)
      rest()
    } else if (phase === 'out' && since < 0.9 && served) {
      tell(served) // it is just coming
    } else hurry()
  }

  // --- rubbing it: only back and forth counts, passing over it is not rubbing ---
  let hand: { x: number; way: number; run: number; turns: number } | null = null
  function rubbed(event: PointerEvent) {
    if (standsStill() || (event.pointerType !== 'mouse' && !event.buttons)) return
    if (!hand) {
      hand = { x: event.clientX, way: 0, run: 0, turns: 0 }
      return
    }
    const by = event.clientX - hand.x
    const way = Math.sign(by)
    hand.x = event.clientX
    hand.run += Math.abs(by)
    if (way && way !== hand.way) {
      if (hand.run > 14 * place.scale) hand.turns++
      hand.way = way
      hand.run = 0
    }
    if (hand.turns) heat = Math.min(1.1, heat + Math.abs(by) / (760 * place.scale))
    if (heat >= 1 && (phase === 'shut' || (phase === 'out' && since > 2))) {
      hand.turns = 0
      hurry()
    }
  }

  const over = new AbortController()
  const { signal } = over
  rub.addEventListener('pointermove', rubbed, { signal })
  rub.addEventListener('pointerleave', () => (hand = null), { signal })
  document.addEventListener('visibilitychange', start, { signal })
  calm.addEventListener('change', start, { signal })
  const resized = new ResizeObserver(() => {
    // It also calls once at the beginning.
    if (section.clientWidth === place.width && section.clientHeight === place.height) return
    fit()
    if (standsStill()) rest()
  })
  const seen = new IntersectionObserver(([entry]) => {
    if (onScreen === entry.isIntersecting) return
    onScreen = entry.isIntersecting
    start()
  })
  resized.observe(section)
  seen.observe(section)
  document.fonts.ready.then(() => signal.aborted || fitText())

  fit()
  begin(0)
  wait = 0.5
  dye(last.hue, last.light)
  dyeBar()
  show(0)
  section.dataset.ready = '' // everything has its place and colour now
  start()

  return {
    next,
    pause: (on) => {
      if (paused === on) return
      paused = on
      start()
    },
    end: () => {
      cancelAnimationFrame(frame)
      over.abort()
      resized.disconnect()
      seen.disconnect()
      if (bar) bar.content = barBefore
    },
  }
}
