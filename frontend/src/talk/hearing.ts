// Tells speech from quiet, and cuts out what was said. Nothing but numbers in and out.

const FRAME = 0.02 // seconds looked at in one go
const BEFORE = 0.5 // kept from before the first loud sound, or the first letter is missing
const PAUSE = 0.9 // this much quiet, and they are done
const LONGEST = 30
const QUIETEST = 0.012 // below this it's never speech

export type Heard = { type: 'start' } | { type: 'end'; samples: Float32Array }

export class Hearing {
  private rate: number
  private rest: number[] = []
  private kept: Float32Array[] = []
  private noise = 0.004 // how loud the room is
  private loud = 0 // seconds of it, of late
  private quiet = 0
  private speaking = false

  constructor(rate: number) {
    this.rate = rate
  }

  reset() {
    this.rest = []
    this.kept = []
    this.loud = this.quiet = 0
    this.speaking = false
  }

  /** `strict`: Genie is talking, so it takes more to count as an interruption. */
  feed(samples: Float32Array, strict = false): Heard | null {
    this.rest.push(...samples)
    const size = Math.round(this.rate * FRAME)
    let result: Heard | null = null
    while (this.rest.length >= size && result?.type !== 'end') {
      result = this.frame(Float32Array.from(this.rest.splice(0, size)), strict) ?? result
    }
    return result
  }

  private frame(frame: Float32Array, strict: boolean): Heard | null {
    const level = Math.sqrt(frame.reduce((sum, x) => sum + x * x, 0) / frame.length)
    const isLoud = level > Math.max(QUIETEST, this.noise * 3) * (strict ? 2 : 1)
    this.kept.push(frame)
    if (!this.speaking) {
      if (!isLoud) this.noise += (level - this.noise) * 0.05
      if (this.kept.length > BEFORE / FRAME) this.kept.shift()
      this.loud = Math.max(0, this.loud + (isLoud ? FRAME : -FRAME))
      if (this.loud < (strict ? 0.3 : 0.14)) return null
      this.speaking = true
      this.quiet = 0
      return { type: 'start' }
    }
    this.quiet = isLoud ? 0 : this.quiet + FRAME
    if (this.quiet < PAUSE && this.kept.length < LONGEST / FRAME) return null
    const samples = new Float32Array(this.kept.length * frame.length)
    this.kept.forEach((each, index) => samples.set(each, index * frame.length))
    this.reset()
    return { type: 'end', samples }
  }
}

const RATE = 16_000 // what Whisper listens at

/** The samples as a WAV file, small enough to send. */
export function wav(samples: Float32Array, rate: number): Blob {
  const step = Math.max(1, rate / RATE)
  const count = Math.floor(samples.length / step)
  const file = new DataView(new ArrayBuffer(44 + count * 2))
  const text = (at: number, letters: string) =>
    [...letters].forEach((letter, index) => file.setUint8(at + index, letter.charCodeAt(0)))
  const out = Math.min(rate, RATE)
  text(0, 'RIFF')
  file.setUint32(4, 36 + count * 2, true)
  text(8, 'WAVEfmt ')
  file.setUint32(16, 16, true)
  file.setUint16(20, 1, true)
  file.setUint16(22, 1, true)
  file.setUint32(24, out, true)
  file.setUint32(28, out * 2, true)
  file.setUint16(32, 2, true)
  file.setUint16(34, 16, true)
  text(36, 'data')
  file.setUint32(40, count * 2, true)
  for (let index = 0; index < count; index++) {
    const part = samples.subarray(Math.floor(index * step), Math.floor((index + 1) * step))
    const value = part.reduce((sum, x) => sum + x, 0) / (part.length || 1)
    file.setInt16(44 + index * 2, Math.max(-1, Math.min(1, value)) * 0x7fff, true)
  }
  return new Blob([file.buffer], { type: 'audio/wav' })
}
