/**
 * Whether this tab is in a live video call (Vimal's live test, 28 Dec: nothing in a live call may
 * navigate away). The visit page's video panel sets it; LiveCallGuard and the visit page read it.
 */
let live = 0

/** This tab is in a call until the returned function is called (once; again does nothing). */
export function holdLiveCall(): () => void {
  let held = true
  live += 1
  return () => {
    if (held) live -= 1
    held = false
  }
}

export const inLiveCall = () => live > 0

export const CALL_OPEN = 'The video call is still open. End it first, then leave this page.'
