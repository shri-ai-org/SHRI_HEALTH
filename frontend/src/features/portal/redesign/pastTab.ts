/*
 * "Visit summaries" in the Health menu has no list page of its own: each past visit links its
 * summary. The menu asks the appointment list to open on Past the next time it shows.
 */
let pastNext = false

export function openPastNext(): void {
  pastNext = true
}

/** Read once by the appointment list when it mounts; the request is used up. */
export function takePastNext(): boolean {
  const next = pastNext
  pastNext = false
  return next
}
