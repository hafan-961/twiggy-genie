// The steam on the login page: ribbons that twist around one path, from the mouth of the tiffin to
// the dish and around it. Drawn on two canvases, because the dish lies between them.
import { clamp, mix, smooth, type Point } from './ease.ts'
import { MIDDLE, MOUTH, RADIUS } from './tiffin.ts'

/** Where everything is, in pixels. */
export type Place = {
  width: number
  height: number
  /** Room to spare, or small like on a phone. */
  wide: boolean
  /** The corner of the tiffin's drawing, and how much larger or smaller than drawn it is. */
  tiffin: Point
  scale: number
  /** The middle of the dish, and about how wide it is. */
  dish: Point
  size: number
}

/** Every point has the direction across the path (nx, ny). */
type OnPath = Point & { nx: number; ny: number }
export type Path = { points: OnPath[]; /** How far along the dish sits, from 0 to 1. */ atDish: number }

const PARTS = 110

/** Sets the direction across the path in every point. */
function across(points: Point[]): OnPath[] {
  return points.map((point, i) => {
    const a = points[Math.max(i - 1, 0)]
    const b = points[Math.min(i + 1, points.length - 1)]
    const length = Math.hypot(b.x - a.x, b.y - a.y) || 1
    return { ...point, nx: -(b.y - a.y) / length, ny: (b.x - a.x) / length }
  })
}

/** Up out of the mouth, over the edge, down under the dish and around it. */
export function pathOf({ tiffin, scale: k, dish, size }: Place): Path {
  const mouth = { x: tiffin.x + MIDDLE * k, y: tiffin.y + (MOUTH + 6) * k }
  const r = size * 0.5
  const v = size * 0.43
  const from = (x: number, y: number): Point => ({ x: mouth.x + x * k, y: mouth.y + y * k })
  const around = (x: number, y: number): Point => ({ x: dish.x + x * r, y: dish.y + y * v })
  const through = [
    from(0, 26),
    from(4, -44),
    from(6, -96),
    from(66, -134),
    { x: mix(mouth.x, dish.x - r, 0.7), y: mouth.y - 92 * k },
    around(-1.02, 0.3),
    around(-0.62, 0.96),
    around(0.3, 1.1),
    around(1.08, 0.5),
    around(1.16, -0.42),
    around(0.55, -1.1),
    around(-0.3, -1.1),
  ]
  let points = evenly(curve(through))
  // Rounder in the bends.
  for (let pass = 0; pass < 12; pass++) {
    points = points.map((p, i) => {
      if (i === 0 || i === PARTS) return p
      const [a, b] = [points[i - 1], points[i + 1]]
      return { x: (a.x + 2 * p.x + b.x) / 4, y: (a.y + 2 * p.y + b.y) / 4 }
    })
  }
  // The dish sits where the path has just come under it.
  const foot = points.map((p) => Math.hypot(p.x - dish.x, p.y - (dish.y + r)))
  return { points: across(points), atDish: foot.indexOf(Math.min(...foot)) / PARTS }
}

/** A smooth curve through all points (Catmull-Rom). */
function curve(through: Point[]): Point[] {
  const last = through.length - 1
  const all: Point[] = []
  for (let i = 0; i < last; i++) {
    const [a, b, c, d] = [
      through[Math.max(i - 1, 0)],
      through[i],
      through[i + 1],
      through[Math.min(i + 2, last)],
    ]
    for (let j = 0; j < 24; j++) {
      const t = j / 24
      const on = (n: 'x' | 'y') =>
        0.5 *
        (2 * b[n] +
          (c[n] - a[n]) * t +
          (2 * a[n] - 5 * b[n] + 4 * c[n] - d[n]) * t * t +
          (3 * b[n] - a[n] - 3 * c[n] + d[n]) * t * t * t)
      all.push({ x: on('x'), y: on('y') })
    }
  }
  return [...all, through[last]]
}

/** The same curve, in parts that are all as long. */
function evenly(points: Point[]): Point[] {
  let sum = 0
  const until = points.map((p, i) => {
    if (i) sum += Math.hypot(p.x - points[i - 1].x, p.y - points[i - 1].y)
    return sum
  })
  let j = 0
  return Array.from({ length: PARTS + 1 }, (_, i) => {
    const want = (sum * i) / PARTS
    while (j < points.length - 2 && until[j + 1] < want) j++
    const t = clamp((want - until[j]) / (until[j + 1] - until[j] || 1))
    return { x: mix(points[j].x, points[j + 1].x, t), y: mix(points[j].y, points[j + 1].y, t) }
  })
}

// --- the ribbons ---

/** One ribbon: how far beside the path, how far it swings, how broad, and its own beat. */
type Strand = {
  colour: string
  beside: number
  swing: number
  broad: number
  turns: number
  start: number
  speed: number
  end: number
}
const STRANDS: Strand[] = [
  { colour: '#e8a53a', beside: 0.16, swing: 0.56, broad: 0.5, turns: 1.3, start: 0.4, speed: 0.9, end: 0.93 },
  { colour: '#f9cf6e', beside: -0.2, swing: 0.5, broad: 0.56, turns: 1.55, start: 2.6, speed: 1.05, end: 0.985 },
  { colour: '#ffe7ad', beside: 0.12, swing: 0.46, broad: 0.56, turns: 1.75, start: 4.5, speed: 1.2, end: 0.9 },
  { colour: '#fff3d6', beside: -0.06, swing: 0.42, broad: 0.5, turns: 1.95, start: 0.9, speed: 1.35, end: 1 },
  { colour: '#fbdc92', beside: 0.2, swing: 0.3, broad: 0.1, turns: 1.95, start: 0.2, speed: 1.35, end: 0.95 },
  { colour: '#fffdf7', beside: -0.12, swing: 0.4, broad: 0.3, turns: 2.15, start: 2.7, speed: 1.5, end: 0.96 },
]
const BEHIND = '#e8a53a'
const IN_FRONT = '#f9cf6e'

/** How thick it is along the way: narrow at the mouth, full in the bend, a point at the end. */
const thick = (s: number) =>
  (0.55 + 0.45 * smooth(s / 0.16)) *
  (1 - 0.36 * smooth((s - 0.4) / 0.2)) *
  (1 - 0.92 * smooth((s - 0.62) / 0.38))

/** The path as it sways right now, and how far an edge can be from it on either side before it folds
 * over itself in a bend. */
type Spine = (OnPath & { plus: number; minus: number })[]

function sway(points: OnPath[], scale: number, time: number): Spine {
  const spine = across(
    points.map(({ x, y, nx, ny }, i) => {
      const s = i / PARTS
      const calm = smooth(s / 0.15) * (1 - smooth((s - 0.5) / 0.15) * 0.6)
      const by = Math.sin(s * 9 - time * 1.5) * 9 * scale * calm
      return { x: x + nx * by, y: y + ny * by }
    }),
  )
  const bends = spine.map((p, i) => {
    if (i === 0 || i === PARTS) return 0
    const [a, b] = [spine[i - 1], spine[i + 1]]
    const [px, py, qx, qy] = [p.x - a.x, p.y - a.y, b.x - p.x, b.y - p.y]
    const angle = Math.atan2(px * qy - py * qx, px * qx + py * qy)
    return (2 * angle) / (Math.hypot(px, py) + Math.hypot(qx, qy))
  })
  /** The sharpest bend nearby counts, and then gently: a limit that jumps would be a notch. */
  const limits = (side: 1 | -1) => {
    const near = <T>(all: T[], i: number, reach: number) => all.slice(Math.max(i - reach, 0), i + reach + 1)
    let sharp = bends.map((bend) => Math.max(bend * side, 0))
    sharp = sharp.map((_, i) => Math.max(...near(sharp, i, 4)))
    for (let pass = 0; pass < 3; pass++) {
      sharp = sharp.map((_, i) => {
        const some = near(sharp, i, 2)
        return some.reduce((sum, bend) => sum + bend, 0) / some.length
      })
    }
    return sharp.map((bend) => 0.74 / Math.max(bend, 1e-4))
  }
  const [plus, minus] = [limits(1), limits(-1)]
  return spine.map((p, i) => ({ ...p, plus: plus[i], minus: minus[i] }))
}

/** Never quite reaches the limit, and hardly changes what is far below it. */
function within(edge: number, plus: number, minus: number) {
  const most = edge > 0 ? plus : minus
  return edge / (1 + (edge / most) ** 4) ** 0.25
}

/** The two edges of a ribbon in one point: how far from the path. */
type Edges = [number, number]
/** By the number of the point. Points it doesn't reach are missing. */
type Ribbon = Edges[]
/** Which part of the path there is steam on, and what of that to draw. */
type Reach = { from: number; to: number; only?: [number, number] }

function edgesOf(strand: Strand, spine: Spine, unit: number, time: number, { from, to, only }: Reach) {
  const ribbon: Ribbon = []
  const [start, stop] = only ?? [0, 1]
  const head = Math.min(to, strand.end)
  const first = Math.floor(Math.max(from, start) * PARTS)
  const last = Math.min(Math.ceil(Math.min(head, stop) * PARTS), PARTS)
  for (let i = first; i <= last; i++) {
    const s = i / PARTS
    const { plus, minus } = spine[i]
    const ends =
      Math.sqrt(clamp((head - s) / 0.2)) * (from > 0 ? smooth((s - from) / 0.22) : 1)
    // The part in front of the dish begins and ends as a point on the path, and stays low on the dish.
    const cut = only ? smooth((s - start) / 0.11) * smooth((stop - s) / 0.11) : 1
    const g = thick(s) * unit * ends
    const wave = s * 2 * Math.PI * strand.turns
    const beat = time * strand.speed
    const middle = g * (strand.beside + strand.swing * Math.sin(wave + strand.start - beat)) * cut
    const half =
      g * strand.broad * (0.66 + 0.34 * Math.sin(wave * 0.8 + strand.start * 2 - beat)) * cut
    const low = only ? Math.min(minus, g * 0.5 * cut + 0.5) : minus
    ribbon[i] = [within(middle - half, plus, low), within(middle + half, plus, low)]
  }
  return ribbon
}

function fillRibbon(pen: CanvasRenderingContext2D, colour: string, ribbon: Ribbon, spine: Spine) {
  const left: Point[] = []
  const right: Point[] = []
  ribbon.forEach(([one, two], i) => {
    const { x, y, nx, ny } = spine[i]
    left.push({ x: x + nx * one, y: y + ny * one })
    right.push({ x: x + nx * two, y: y + ny * two })
  })
  if (left.length < 3) return
  const all = [...left, ...right.reverse()]
  const end = all[all.length - 1]
  pen.fillStyle = colour
  pen.beginPath()
  pen.moveTo((all[0].x + end.x) / 2, (all[0].y + end.y) / 2)
  all.forEach((a, i) => {
    const b = all[(i + 1) % all.length]
    pen.quadraticCurveTo(a.x, a.y, (a.x + b.x) / 2, (a.y + b.y) / 2)
  })
  pen.fill()
}

/** All ribbons, on a backing that closes the pinholes where they part. */
function weave(
  pen: CanvasRenderingContext2D,
  strands: Strand[],
  backing: string,
  spine: Spine,
  unit: number,
  time: number,
  reach: Reach,
) {
  const ribbons = strands.map((strand) => edgesOf(strand, spine, unit, time, reach))
  const whole: Ribbon = []
  for (const ribbon of ribbons) {
    ribbon.forEach(([one, two], i) => {
      const so = whole[i]
      whole[i] = so ? [Math.min(so[0], one), Math.max(so[1], two)] : [one, two]
    })
  }
  // The backing also rounds off the corners between two ribbons that cross.
  const first = whole.findIndex(Boolean)
  const usual = (i: number, side: 0 | 1) => {
    const near = Math.min(4, i - first, whole.length - 1 - i) // less towards the ends: a tip stays a tip
    let sum = 0
    for (let j = i - near; j <= i + near; j++) sum += whole[j][side]
    return sum / (2 * near + 1)
  }
  const rounded = whole.map(([one, two], i): Edges => [
    Math.min(one, usual(i, 0)),
    Math.max(two, usual(i, 1)),
  ])
  fillRibbon(pen, backing, rounded, spine)
  ribbons.forEach((ribbon, i) => fillRibbon(pen, strands[i].colour, ribbon, spine))
}

/** A curl that branches off: a ribbon rolled up at its tip. */
const CURL = { at: 0.31, size: 74, lean: 0.35 }
const CURL_LAYERS: [colour: string, broad: number, beside: number][] = [
  ['#f0b54c', 1, 0.16],
  ['#ffe2a0', 0.8, -0.06],
  ['#fff7e4', 0.42, -0.24],
]

function drawCurl(
  pen: CanvasRenderingContext2D,
  points: OnPath[],
  size: number,
  grown: number,
  time: number,
) {
  const { x: rootX, y: rootY, nx, ny } = points[Math.round(CURL.at * PARTS)]
  let angle = Math.atan2(-ny, -nx) + CURL.lean + Math.sin(time * 1.3 + CURL.at * 20) * 0.1
  let x = rootX - Math.cos(angle) * size * 0.1
  let y = rootY - Math.sin(angle) * size * 0.1
  const middle: { x: number; y: number; angle: number; u: number }[] = []
  for (let i = 0; i <= 44; i++) {
    const u = i / 44
    middle.push({ x, y, angle, u })
    const step = size * 0.082 * (1 - u * 0.62) * grown
    x += Math.cos(angle) * step
    y += Math.sin(angle) * step
    angle += (0.018 + 0.255 * u ** 1.5) * (0.55 + 0.45 * grown)
  }
  for (const [colour, broad, beside] of CURL_LAYERS) {
    const edge = (side: number) =>
      middle.map((p): Point => {
        const w = (size * 0.17 * (1 - p.u) ** 0.7 * (0.6 + 0.4 * grown) + 0.6) * (beside + side * broad)
        return { x: p.x - Math.sin(p.angle) * w, y: p.y + Math.cos(p.angle) * w }
      })
    pen.fillStyle = colour
    pen.beginPath()
    for (const p of [...edge(-1), ...edge(1).reverse()]) pen.lineTo(p.x, p.y)
    pen.fill()
  }
}

/** How much steam there is: all of it from `from` to `to`, two places on the path from 0 to 1. */
export type Amount = { from: number; to: number; /** 1: the dish lies in it. */ around: number }

export function drawSteam(
  [behind, front]: CanvasRenderingContext2D[],
  { points, atDish }: Path,
  { scale, wide }: Place,
  { from, to, around }: Amount,
  time: number,
) {
  if (to <= 0.01) return
  const spine = sway(points, scale, time)
  const unit = (wide ? 64 : 56) * scale
  const grown = smooth((to - CURL.at) / 0.22) * (1 - smooth((from - CURL.at + 0.12) / 0.15))
  if (grown > 0.03) drawCurl(behind, points, CURL.size * scale * (wide ? 1 : 0.85), grown, time)
  weave(behind, STRANDS, BEHIND, spine, unit, time, { from, to })
  // Some of it passes in front of the dish's foot, so that the dish lies in the steam and not on it.
  const only: [number, number] = [atDish - 0.13, atDish + 0.13]
  if (to <= only[0] || around <= 0.02) return
  const lap = STRANDS.slice(1).map((strand) => ({
    ...strand,
    beside: strand.beside + 0.12,
    broad: strand.broad * 0.72 * around,
  }))
  weave(front, lap, IN_FRONT, spine, unit * 0.82, time, { from, to, only })
}

// --- the puffs ---

/** A bit of steam that slips out under the lid. */
export type Puff = Point & {
  vx: number
  vy: number
  size: number
  side: number
  colour: string
  age: number
  life: number
}

export function puff({ tiffin, scale: k }: Place, strength: number): Puff {
  const side = Math.random() < 0.5 ? -1 : 1
  return {
    side,
    colour: Math.random() < 0.4 ? '#f9cf6e' : '#fff3d6',
    x: tiffin.x + (MIDDLE + side * RADIUS * (0.55 + 0.5 * Math.random())) * k,
    y: tiffin.y + (MOUTH + 2) * k,
    vx: side * (30 + 90 * Math.random()) * k * strength,
    vy: -(50 + 90 * Math.random()) * k * strength,
    size: (9 + 13 * Math.random()) * strength,
    age: 0,
    life: 0.6 + 0.6 * Math.random(),
  }
}

export function movePuff(it: Puff, scale: number, seconds: number) {
  it.x += it.vx * seconds
  it.y += it.vy * seconds
  it.vx *= 1 - seconds * 1.6
  it.vy -= 40 * scale * seconds
}

/** The steam of the logo, around its own middle. */
const WISP = new Path2D(
  'M0 9.500c-5.800-1-8.600-3.900-7.400-7.100C-6.100-1-1.200-.6.300-3.500c.7-1.400.6-2.900 0-4.200 5.500 1.600 8 5.400 6.300 8.900C4.900 4.600.5 4.400-.3 6.900c-.3.900-.1 1.800.3 2.600z',
)

export function drawPuff(pen: CanvasRenderingContext2D, it: Puff, scale: number) {
  const big = it.size * Math.sin(Math.PI * Math.min(1, (it.age / it.life) * 0.85 + 0.15)) * scale * 0.13
  if (big <= 0) return
  pen.save()
  pen.translate(it.x, it.y)
  pen.rotate(Math.atan2(it.vx, -it.vy) * 0.8)
  pen.scale(big * it.side, big)
  pen.fillStyle = it.colour
  pen.fill(WISP)
  pen.restore()
}
