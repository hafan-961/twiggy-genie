// The big tiffin on the login page: how it is drawn, and how its lid, tiers, clips and handle move.
// It is a cylinder seen a little from above, in a box of 400 by 560.
import { short, type Point } from './ease.ts'

export const MIDDLE = 200
export const RADIUS = 128
/** Heights in the drawing: under the lid, and the foot it stands on. */
export const MOUTH = 206
const TIER = 104
export const FOOT = MOUTH + 3 * TIER

/** The enamel takes the hue of the background. Here is how light and how strong each part of it is. */
export const ENAMEL: Record<string, [lightness: number, strength: number]> = {
  base: [0.425, 0.161],
  dark: [0.278, 0.102],
  darkest: [0.238, 0.088],
  dim: [0.388, 0.147],
  mid: [0.483, 0.18],
  light: [0.596, 0.189],
  gleam: [0.876, 0.076],
  inside: [0.233, 0.079],
  'knob-lit': [0.735, 0.147],
  knob: [0.517, 0.192],
  'knob-dark': [0.252, 0.093],
  strap: [0.446, 0.169],
  'strap-dark': [0.346, 0.131],
  'strap-gleam': [0.746, 0.137],
  clip: [0.551, 0.189],
  'clip-gleam': [0.793, 0.115],
  'lug-gleam': [0.762, 0.125],
}
const enamel = (part: string) => `var(--enamel-${part})`

/** How flat the circle looks at a height: it opens up further down. */
const flat = (y: number) => 15 + (y - 190) * 0.034

/** A strip around the front of the cylinder, from height y1 to y2. */
const band = (y1: number, y2: number, r = RADIUS) =>
  `M${MIDDLE - r} ${short(y1)}A${r} ${short(flat(y1))} 0 0 0 ${MIDDLE + r} ${short(y1)}` +
  `L${MIDDLE + r} ${short(y2)}A${r} ${short(flat(y2))} 0 0 1 ${MIDDLE - r} ${short(y2)}Z`

/** A patch of the front between two angles, so that a shine follows the curve. */
function patch(from: number, to: number, y1: number, y2: number, r = RADIUS, round = 0) {
  const at = (degrees: number, y: number): Point => {
    const t = (degrees * Math.PI) / 180
    return { x: MIDDLE + r * Math.sin(t), y: y + flat(y) * Math.cos(t) }
  }
  const p = ({ x, y }: Point, down = 0) => `${short(x)} ${short(y + down)}`
  const between = (a: Point, b: Point) => p({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 })
  const [a, b, c, d] = [at(from, y1), at(to, y1), at(to, y2), at(from, y2)]
  if (!round) return `M${p(a)}L${p(b)}L${p(c)}L${p(d)}Z`
  return (
    `M${p(a, round)}Q${p(a)} ${between(a, b)}Q${p(b)} ${p(b, round)}` +
    `L${p(c, -round)}Q${p(c)} ${between(c, d)}Q${p(d)} ${p(d, -round)}Z`
  )
}

/** Painted leaves around the front, narrower towards the sides. */
function leaves(y: number, size = 1) {
  let all = ''
  for (let degrees = -81; degrees <= 81; degrees += 13.5) {
    const t = (degrees * Math.PI) / 180
    const x = short(MIDDLE + RADIUS * Math.sin(t))
    const down = short(y + flat(y) * Math.cos(t))
    const dot = `<circle cx="14.6" cy="-5" r="2.6" fill="${enamel('base')}"/>`
    all += `<g transform="translate(${x} ${down}) scale(${(size * Math.cos(t)).toFixed(3)} ${size})">
      <path d="M0 0C-9-6-8-20 0-29 8-20 9-6 0 0Z" fill="${enamel('base')}"/>
      <path d="M0-4C-2.500-9-2.500-15 0-21 2.500-15 2.500-9 0-4Z" fill="#ffd763"/>${degrees < 80 ? dot : ''}</g>`
  }
  return all
}

/** The steam of the logo between two sprigs, on the middle tier. */
const crest = (y: number) => `<g transform="translate(${MIDDLE + 14} ${y})" fill="${enamel('base')}">
  <path transform="scale(2.350) translate(-24 -9)" d="M24 17.500c-5.800-1-8.600-3.900-7.400-7.100 1.300-3.400 6.200-3 7.700-5.900.7-1.400.6-2.900 0-4.200 5.500 1.600 8 5.400 6.300 8.900-1.700 3.400-6.100 3.200-6.900 5.700-.3.900-.1 1.800.3 2.600z"/>
  ${[-1, 1]
    .map(
      (side) => `<g transform="scale(${side} 1)">
        <path d="M26 20C40 24 58 18 70 4" fill="none" stroke="${enamel('base')}" stroke-width="3" stroke-linecap="round"/>
        <path d="M40 20C40 8 48 2 57 0 57 10 50 18 40 20ZM44 22C52 30 62 30 70 25 63 17 53 16 44 22ZM68 7C66-2 70-9 77-13 81-5 77 3 68 7Z"/></g>`,
    )
    .join('')}</g>`

type Stop = [at: number, colour: string, opacity?: number]
const stops = (...all: Stop[]) =>
  all
    .map(([at, c, o = 1]) => `<stop offset="${at}" stop-color="${c}" stop-opacity="${o}"/>`)
    .join('')
const paint = (id: string) => `fill="url(#tiffin-${id})"`
/** From left to right, over the whole width of the tiffin. */
const across = (extra: number) =>
  `gradientUnits="userSpaceOnUse" x1="${MIDDLE - RADIUS - extra}" x2="${MIDDLE + RADIUS + extra}" y1="0" y2="0"`
const DOWN = 'x1="0" x2="0" y1="0" y2="1"'

// Once, for both drawings: they are on the same page.
const PAINTS = `<defs>
  <linearGradient id="tiffin-body" ${across(0)}>${stops([0, '#b4701a'], [0.06, '#d9962b'], [0.18, '#f6c545'], [0.33, '#ffdf78'], [0.5, '#fdd256'], [0.68, '#efb238'], [0.84, '#cc8420'], [0.95, '#a45f12'], [1, '#bd7a24'])}</linearGradient>
  <linearGradient id="tiffin-rim" ${across(6)}>${stops([0, enamel('dark')], [0.12, enamel('base')], [0.26, enamel('light')], [0.36, enamel('mid')], [0.7, enamel('dim')], [1, enamel('darkest')])}</linearGradient>
  <linearGradient id="tiffin-clip">${stops([0, enamel('clip')], [0.4, enamel('base')], [1, enamel('dark')])}</linearGradient>
  <linearGradient id="tiffin-under" ${DOWN}>${stops([0, '#6b2a00', 0.55], [1, '#8a4300', 0])}</linearGradient>
  <linearGradient id="tiffin-low" ${DOWN}>${stops([0, '#8a4300', 0], [1, '#6b2a00', 0.42])}</linearGradient>
  <linearGradient id="tiffin-shine" ${DOWN}>${stops([0, '#fff', 0.95], [0.55, '#fff', 0.72], [1, '#fff', 0.3])}</linearGradient>
  <linearGradient id="tiffin-grip" ${DOWN}>${stops([0, '#ffe58a'], [0.25, '#fff3c4'], [0.45, '#f6c545'], [1, '#a45f12'])}</linearGradient>
  <radialGradient id="tiffin-dome" gradientUnits="userSpaceOnUse" cx="150" cy="158" r="170">${stops([0, '#ffeaa0'], [0.3, '#fdd457'], [0.62, '#eeb038'], [0.86, '#c67d1d'], [1, '#9c5a10'])}</radialGradient>
  <radialGradient id="tiffin-knob" cx=".34" cy=".28" r=".8">${stops([0, enamel('knob-lit')], [0.28, enamel('knob')], [0.7, enamel('dim')], [1, enamel('knob-dark')])}</radialGradient>
  <radialGradient id="tiffin-inside" cx=".5" cy=".9" r=".9">${stops([0, '#ffcf58'], [0.45, '#b3561a'], [1, enamel('inside')])}</radialGradient>
</defs>`

const rim = (y: number) =>
  `<path d="${band(y, y + 12, RADIUS + 5)}" ${paint('rim')}/>
  <path d="${patch(-66, -22, y + 2.5, y + 5.5, RADIUS + 5)}" fill="${enamel('gleam')}" opacity=".85"/>`

/** The opening of a tier, seen when the ones above it lift. */
const opening = (y: number) =>
  `<ellipse cx="${MIDDLE}" cy="${y}" rx="${RADIUS + 5}" ry="${short(flat(y) + 1)}" fill="${enamel('mid')}"/>
  <ellipse cx="${MIDDLE}" cy="${y + 1}" rx="${RADIUS - 5}" ry="${short(flat(y) - 2.5)}" ${paint('inside')}/>`

/** The front of a tier. The last one is round at the bottom. */
function wall(y: number, art: string, last = false) {
  const end = y + TIER
  const [left, right] = [MIDDLE - RADIUS, MIDDLE + RADIUS]
  const bottom =
    `C${right} ${end - 8} ${right - 18} ${end} ${right - 30} ${end + 4}` +
    `A${RADIUS - 30} ${short(flat(end) * 0.78)} 0 0 1 ${left + 30} ${end + 4}` +
    `C${left + 18} ${end} ${left} ${end - 8} ${left} ${end - 34}Z`
  const curve = (at: number) => `A${RADIUS} ${short(flat(at))} 0 0 0 ${right}`
  const shape = last
    ? `M${left} ${y + 6}${curve(y)} ${y + 6}V${end - 34}${bottom}`
    : band(y + 6, end + 4)
  const shade = `<path d="M${left} ${end - 34}${curve(end - 34)} ${end - 34}${bottom}" ${paint('low')}/>`
  const until = end - (last ? 26 : 13)
  return `<path d="${shape}" ${paint('body')}/>${art}
    <path d="${band(y + 10, y + 30)}" ${paint('under')}/>${last ? shade : ''}
    <path d="${patch(-49, -33, y + 23, until, RADIUS, 9)}" ${paint('shine')}/>
    <path d="${patch(-29, -26, y + 23, until, RADIUS, 5)}" fill="#fff" opacity=".5"/>
    <path d="${patch(66, 74, y + 22, end - (last ? 30 : 12), RADIUS, 8)}" fill="#ffdf9a" opacity=".42"/>`
}

/** What holds the strap on both sides of a tier. */
const lugs = (y: number) =>
  [47, 325]
    .map(
      (x) => `<rect x="${x}" y="${y}" width="28" height="24" rx="5" ${paint('clip')}/>
        <rect x="${x + 3}" y="${y + 3}" width="20" height="4" rx="2" fill="${enamel('lug-gleam')}" opacity=".8"/>`,
    )
    .join('')

const SIDES = [
  { side: -1, x: 49 },
  { side: 1, x: 351 },
]
const clips = SIDES.map(
  ({ x }) => `<g class="clip"><g transform="translate(${x} 0)">
    <rect x="-15" y="424" width="30" height="82" rx="13" fill="${enamel('dark')}"/>
    <rect x="-13" y="422" width="26" height="80" rx="12" ${paint('clip')}/>
    <rect x="-8.500" y="430" width="5" height="60" rx="2.500" fill="${enamel('clip-gleam')}" opacity=".85"/>
    <circle cx="1" cy="440" r="7.500" fill="#a45f12"/>
    <circle cx="0" cy="439" r="6.800" fill="#ffd763"/>
    <circle cx="-2" cy="437" r="2.200" fill="#fff"/></g></g>`,
).join('')

const strap = (part: string, width: number, x: number, y = x) =>
  `<path d="M49 486V126C49 78 74 54 118 54H282C326 54 351 78 351 126V486" fill="none" stroke="${enamel(part)}" stroke-width="${width}" stroke-linecap="${width < 4 ? 'round' : 'butt'}" transform="translate(${x} ${y})"/>`
const handle = `<g class="handle">
  ${strap('darkest', 19, 2.5, 1.5)}${strap('strap', 16, 0)}${strap('strap-dark', 5, 4.5)}${strap('strap-gleam', 3, -3.5)}
  <rect x="134" y="37" width="132" height="33" rx="16.500" fill="#5a2c00"/>
  <rect x="134" y="35" width="132" height="33" rx="16.500" ${paint('grip')}/>
  <rect x="152" y="41" width="70" height="5" rx="2.500" fill="#fff" opacity=".9"/>
  <rect x="141" y="34" width="9" height="35" rx="4.500" ${paint('clip')}/>
  <rect x="250" y="34" width="9" height="35" rx="4.500" ${paint('clip')}/></g>`

const shadow = `<path d="M96 ${FOOT + 6}C150 ${FOOT + 26} 300 ${FOOT + 30} 470 ${FOOT + 12} 520 ${FOOT + 4} 500 ${FOOT - 14} 430 ${FOOT - 16}L250 ${FOOT - 18}Z" opacity=".34"/>
  <ellipse cx="${MIDDLE + 4}" cy="${FOOT + 6}" rx="${RADIUS - 22}" ry="19" opacity=".5"/>`

const lid = `<g class="lid">
  <path d="${band(MOUTH - 6, MOUTH + 9, RADIUS + 8)}" fill="${enamel('darkest')}"/>
  <path d="M66 199C72 166 122 140 200 140S328 166 334 199A134 ${short(flat(MOUTH) + 1)} 0 0 1 66 199Z" ${paint('dome')}/>
  <path d="M104 180C116 161 142 151 170 148 156 160 138 172 128 191 118 191 103 188 104 180Z" fill="#fff" opacity=".82"/>
  <path d="M292 190C288 174 272 162 258 156 284 160 304 172 308 188Z" fill="#ffe3a0" opacity=".45"/>
  <path d="${band(MOUTH - 9, MOUTH + 5, RADIUS + 8)}" ${paint('rim')}/>
  <path d="${patch(-66, -20, MOUTH - 6.5, MOUTH - 3, RADIUS + 8)}" fill="${enamel('gleam')}" opacity=".9"/>
  <ellipse cx="200" cy="143" rx="30" ry="6.500" fill="#8a4300" opacity=".5"/>
  <path d="M181 140C188 134 189 130 189 124H211C211 130 212 134 219 140A19 4.500 0 0 1 181 140Z" ${paint('rim')}/>
  <circle cx="200" cy="111" r="18" ${paint('knob')}/>
  <ellipse cx="194" cy="104" rx="5.500" ry="3.800" fill="#fff" opacity=".92" transform="rotate(-28 194 104)"/></g>`

const TIERS = [0, 1, 2].map((nr) => MOUTH + nr * TIER)
const tier = (nr: number, inside: string) => `<g class="tier-${nr}">${inside}</g>`

/** Behind the steam: the shadow, the handle, and the inside of every tier. */
export const BACK =
  PAINTS + shadow + handle + [2, 1, 0].map((nr) => tier(nr, opening(TIERS[nr]))).join('')

/** In front of the steam. */
export const FRONT = [
  tier(
    2,
    lugs(TIERS[2] + 22) + opening(TIERS[2]) + wall(TIERS[2], leaves(FOOT - 38, 0.92), true) + rim(TIERS[2]),
  ),
  clips,
  tier(
    1,
    lugs(TIERS[1] + 22) + opening(TIERS[1]) + wall(TIERS[1], crest(TIERS[1] + 62)) + rim(TIERS[1]),
  ),
  tier(0, lugs(TIERS[0] + 22) + wall(TIERS[0], leaves(TIERS[1] - 12)) + rim(TIERS[0])),
  lid,
].join('')

/** Where the parts are, against how they stand when it is shut. */
export type Pose = {
  lid: Point & { turn: number }
  /** How far the tiers stand apart. */
  gap: number
  /** 1 is its real height. Less is squashed, more is stretched. */
  tall: number
  /** 1: the handle leans back and the clips are open. */
  back: number
  /** From 0 to about 1: how hard it shakes. */
  heat: number
}

/** Finds the parts in the two drawings, and gives back what moves them. */
export function tiffin(section: HTMLElement) {
  const all = (selector: string) => [...section.querySelectorAll<SVGElement>(selector)]
  const drawings = all('.tiffin')
  const tiers = [0, 1, 2].map((nr) => all(`.tier-${nr}`))
  const clipParts = all('.clip')
  const [lidPart] = all('.lid')
  const [handlePart] = all('.handle')

  return ({ lid, gap, tall, back, heat }: Pose, place: Point, scale: number, time: number) => {
    /** Every part shakes to its own beat. */
    const shake = (nr: number, speed: number) => Math.sin(time * speed + nr * 2.1) * heat * heat
    const lifted = gap * (gap > 0 ? 1 : 0.25) // they can't sink far into each other
    const wide = 1 + (1 - tall) * 0.7
    for (const drawing of drawings) {
      drawing.style.transform =
        `translate(${place.x}px, ${place.y}px) scale(${scale}) translate(${MIDDLE}px, ${FOOT}px) ` +
        `rotate(${shake(1, 47) * 1.5}deg) scale(${wide}, ${tall}) translate(${-MIDDLE}px, ${-FOOT}px)`
    }
    tiers.forEach((parts, nr) => {
      const move = `translate(${short(shake(nr, 61) * 3)} ${short(-lifted * (2 - nr) * 0.9)})`
      for (const part of parts) part.setAttribute('transform', move)
    })
    const x = lid.x + shake(4, 53) * 3
    const y = Math.min(lid.y, 5) - lifted * 1.8 - Math.abs(shake(5, 38)) * 11
    const turn = lid.turn + shake(6, 44) * 3
    lidPart.setAttribute(
      'transform',
      `translate(${short(x)} ${short(y)}) rotate(${short(turn)} ${MIDDLE} ${MOUTH})`,
    )
    const lower = 24.3 * back - Math.abs(shake(7, 57)) * 4
    handlePart.setAttribute(
      'transform',
      `translate(0 ${short(lower)}) scale(1 ${(1 - 0.05 * back).toFixed(4)})`,
    )
    SIDES.forEach(({ side, x: at }, nr) => {
      const open = -side * (back * 24 + Math.abs(shake(side, 71)) * 16)
      clipParts[nr].setAttribute('transform', `rotate(${short(open)} ${at} 498)`)
    })
  }
}
