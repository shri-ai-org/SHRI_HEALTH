// SHRI_HEALTH: the visit workspace's states and its one main action per state (W17, #635, Vimal's
// spec 7691606971 and decisions 7693863660). Waiting → [Start consultation] → In consultation →
// [Wrap up] → Wrap up → [Sign & finish] → Done → [Next patient]. Until #639's backend is on main,
// Start consultation sets "with provider" (recordVisitStatus) and Sign & finish signs the note
// (signNote); the caller passes those actions in. The state names match the contract's VisitState
// (#639): waiting, in-consultation, wrapping-up, done.

export type VisitState = 'waiting' | 'in-consultation' | 'wrapping-up' | 'done'

export const VISIT_STATES: readonly { state: VisitState; label: string }[] = [
  { state: 'waiting', label: 'Waiting' },
  { state: 'in-consultation', label: 'In consultation' },
  { state: 'wrapping-up', label: 'Wrap up' },
  { state: 'done', label: 'Done' },
]

export type VisitAction = 'start' | 'wrap-up' | 'sign' | 'next' | 'prepare-note' | 'fold-chart' | 'fold-assist' | 'close-panel'

export interface MainAction {
  action: VisitAction
  label: string
  /** The shortcut as shown in its tooltip. */
  keys: string
}

const MAIN: Record<VisitState, MainAction> = {
  waiting: { action: 'start', label: 'Start consultation', keys: 'Alt+S' },
  'in-consultation': { action: 'wrap-up', label: 'Wrap up', keys: 'Alt+W' },
  'wrapping-up': { action: 'sign', label: 'Sign and finish', keys: 'Ctrl+Enter' },
  done: { action: 'next', label: 'Next patient', keys: '' },
}

/** What the user may do, from the workspace's access (visitWorkspace.ts). */
export interface VisitAllowed {
  start: boolean
  document: boolean
  /** Sign & finish also closes the visit, so it needs encounters:close (#639): MD and APP only. */
  finish: boolean
}

/** The one main action for this state, or null when the user's role can't take it. */
export function mainAction(state: VisitState, allowed: VisitAllowed): MainAction | null {
  const main = MAIN[state]
  if (main.action === 'start' && !allowed.start) return null
  if (main.action === 'wrap-up' && !allowed.document) return null
  if (main.action === 'sign' && !allowed.finish) return null
  return main
}

/** The state after a main action succeeds. */
export function nextState(state: VisitState): VisitState {
  const order = VISIT_STATES.map((s) => s.state)
  return order[Math.min(order.indexOf(state) + 1, order.length - 1)]!
}

/** The workspace's shortcut for a key press, or null. Alt+letter uses the physical key (`code`), so
 *  it works whatever character the layout types; Ctrl or ⌘ + Enter is Sign & finish. */
export function shortcutFor(ev: Pick<KeyboardEvent, 'key' | 'code' | 'altKey' | 'ctrlKey' | 'metaKey' | 'shiftKey'>): VisitAction | null {
  if (ev.key === 'Escape' && !ev.altKey && !ev.ctrlKey && !ev.metaKey) return 'close-panel'
  if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey) && !ev.altKey) return 'sign'
  if (!ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return null
  switch (ev.code) {
    case 'KeyS':
      return 'start'
    case 'KeyW':
      return 'wrap-up'
    case 'KeyP':
      return 'prepare-note'
    case 'Digit1':
      return 'fold-chart'
    case 'Digit3':
      return 'fold-assist'
    default:
      return null
  }
}
