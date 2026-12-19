// D126: the mic on every free-text field. The browser's speech recognition sends the audio to the
// browser maker's service, so until a speech service under a BAA is chosen (Q37) the fields that
// gain a mic for D126 show it only in a build with VITE_FEATURE_DICTATION_FIELDS=on: the demo and
// development servers, synthetic data only (D12). Off by default. The mics that existed before
// D126 keep their own rule (the clinic's AI switch) and are not governed by this flag.

/** True only in a build with VITE_FEATURE_DICTATION_FIELDS=on. Read when called, so a test can switch it. */
export function dictationFieldsOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_DICTATION_FIELDS === 'on'
}

/**
 * The spoken words go in at the cursor, with a space either side where words would otherwise
 * touch. `max` (the field's maxLength) clips them; `clipped` says some did not fit. `end` is
 * where the cursor goes after them.
 */
export function insertSpoken(text: string, at: number, spoken: string, max?: number): { text: string; end: number; clipped: boolean } {
  const i = Math.max(0, Math.min(at, text.length))
  const before = text.slice(0, i)
  const after = text.slice(i)
  const words = spoken.trim()
  if (!words) return { text, end: i, clipped: false }
  const lead = before && !/\s$/.test(before) ? ' ' : ''
  const trail = after && !/^[\s.,;:!?)]/.test(after) ? ' ' : ''
  let mid = words
  let clipped = false
  if (max !== undefined && max >= 0) {
    const room = max - before.length - after.length - lead.length - trail.length
    if (room < mid.length) {
      mid = mid.slice(0, Math.max(0, room)).trimEnd()
      clipped = true
    }
  }
  if (!mid) return { text, end: i, clipped }
  return { text: before + lead + mid + trail + after, end: (before + lead + mid).length, clipped }
}
