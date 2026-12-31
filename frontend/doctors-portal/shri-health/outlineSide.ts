// SHRI_HEALTH: which side of the head an AI outline lies on, counted on every slice of it.
// Only for a slice with the patient's right on its left (`Series.axial`). The middle is the middle of
// the head's own picture, not of the frame.

import type { OutlineSide } from './pathway'
import type { Series } from './scanAi'

/** Closer to the middle than this share of the head's width counts for neither side. */
const MIDDLE = 0.04
/** From this share on one side it is that side; both need at least `BOTH`. */
const ONE = 0.9
const BOTH = 0.25
/** Brighter than this (HU) is the head, not air. */
const AIR = -300

/** The middle column of the head on this slice, and how wide it is; undefined when it can't be told. */
export function headMiddle(image: Series, pixels: Uint8Array): { middle: number; width: number } | undefined {
  const { rows, columns } = image
  if (!image.axial || image.bits !== 16) return undefined
  const view = new DataView(pixels.buffer, pixels.byteOffset, pixels.byteLength)
  const values = new Float32Array(rows * columns)
  let low = Infinity
  for (let i = 0; i < values.length; i++) {
    const v = (image.signed ? view.getInt16(i * 2, true) : view.getUint16(i * 2, true)) * image.slope + image.intercept
    values[i] = v
    if (v < low) low = v
  }
  const air = Math.max(AIR, low)
  // Columns with a real part of the head in them: a stray bright dot moves nothing.
  const filled = Array.from({ length: columns }, (_, c) => {
    let n = 0
    for (let r = 0; r < rows; r++) if (values[r * columns + c]! > air) n++
    return n
  })
  const enough = Math.max(...filled) * 0.05
  const from = filled.findIndex((n) => n > enough)
  const to = filled.findLastIndex((n) => n > enough)
  return from < 0 || to <= from ? undefined : { middle: (from + to) / 2, width: to - from }
}

export interface Sides {
  side: OutlineSide
  /** The part of all of it on the patient's right, 0 to 1; absent when most of it is by the middle. */
  rightShare?: number
}

/** The side of the whole outline, every slice of it: one slice alone can be on the other side. */
export function sidesOf(masks: readonly Uint8Array[], columns: number, head: { middle: number; width: number }): Sides {
  const margin = head.width * MIDDLE
  let all = 0
  let onRight = 0
  let right = 0
  let left = 0
  for (const mask of masks) {
    for (let i = 0; i < mask.length; i++) {
      if (!mask[i]) continue
      const c = i % columns
      all++
      if (c < head.middle) onRight++
      if (c < head.middle - margin) right++
      else if (c > head.middle + margin) left++
    }
  }
  if (all === 0 || right + left < all / 2) return { side: 'unclear' }
  const share = right / (right + left)
  const side = share >= ONE ? 'right' : share <= 1 - ONE ? 'left' : Math.min(share, 1 - share) >= BOTH ? 'both' : 'unclear'
  return { side, rightShare: onRight / all }
}
