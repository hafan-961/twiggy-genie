// Colours from their lightness, strength and hue (OKLCH). Worked out here and not in CSS, because
// older browsers can't, and there a colour that is missing would be black.

/** As strong as asked, or as strong as a screen can show it. */
export function colour(lightness: number, strength: number, hue: number): string {
  const angle = (hue * Math.PI) / 180
  for (let c = strength; ; c -= 0.004) {
    const a = c * Math.cos(angle)
    const b = c * Math.sin(angle)
    const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3
    const rgb = [
      4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
      -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
      -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
    ]
    if (c <= 0 || rgb.every((v) => v > -0.001 && v < 1.001)) return '#' + rgb.map(hex).join('')
  }
}

function hex(linear: number) {
  const v = linear <= 0.0031308 ? 12.92 * linear : 1.055 * linear ** (1 / 2.4) - 0.055
  return Math.round(255 * Math.min(Math.max(v, 0), 1))
    .toString(16)
    .padStart(2, '0')
}
