// The few sums that the drawing on the login page needs.

export type Point = { x: number; y: number }

export const clamp = (value: number, least = 0, most = 1) => Math.min(Math.max(value, least), most)
export const mix = (from: number, to: number, part: number) => from + (to - from) * part
/** From 0 to 1, slow at both ends. */
export const smooth = (part: number) => {
  const t = clamp(part)
  return t * t * (3 - 2 * t)
}
/** Short enough for an SVG attribute. */
export const short = (value: number) => value.toFixed(1)
