/*
 * "Visit summaries" in the Health menu has no list page of its own: each past visit links its
 * summary. The menu asks the appointment list to show Past: at once when the list is already
 * open (it listens), otherwise the next time it mounts.
 */
let pastNext = false
const listeners = new Set<() => void>()

export function openPastNext(): void {
  pastNext = true
  for (const l of listeners) l()
}

/** The open appointment list listens, so the menu works while Visits already shows. */
export function onPastRequested(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** Read once by the appointment list when it mounts; the request is used up. */
export function takePastNext(): boolean {
  const next = pastNext
  pastNext = false
  return next
}
