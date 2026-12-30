// SHRI_HEALTH: which side of the head an AI outline lies on, counted on the slice where it is largest.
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

export function outlineSide(image: Series, pixels: Uint8Array, outline: Uint8Array): OutlineSide {
  const { rows, columns } = image
  if (!image.axial || image.bits !== 16 || outline.length < rows * columns) return 'unclear'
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
  if (from < 0 || to <= from) return 'unclear'
  const middle = (from + to) / 2
  const margin = (to - from) * MIDDLE
  let right = 0
  let left = 0
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < columns; c++) {
      if (!outline[r * columns + c]) continue
      if (c < middle - margin) right++
      else if (c > middle + margin) left++
    }
  }
  const all = right + left
  if (all === 0) return 'unclear'
  const share = right / all
  if (share >= ONE) return 'right'
  if (share <= 1 - ONE) return 'left'
  return Math.min(share, 1 - share) >= BOTH ? 'both' : 'unclear'
}
