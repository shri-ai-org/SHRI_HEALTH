/**
 * W17 slice 2 (#635): the visit-state bar. It shows where the visit is (Waiting, In consultation,
 * Wrap up, Done) and the one main action for that state, with its keyboard shortcut. The actions
 * themselves are passed in (today's recordVisitStatus and signNote until #639's backend lands), so
 * the bar only moves on when an action succeeds; a failed action keeps the state and says so.
 */

import { useEffect, useState } from 'react'

import { mainAction, nextState, shortcutFor, VISIT_STATES, type VisitAction, type VisitAllowed, type VisitState } from '../../../shri-health/visitState'

import { cn } from '../lib/cn'

export interface VisitStateBarProps {
  initial: VisitState
  allowed: VisitAllowed
  /** Runs the main action; resolves true when it succeeded. */
  onAction: (action: VisitAction) => Promise<boolean>
  /** Shortcuts the bar doesn't own (fold a column, close a panel, prepare the note). */
  onShortcut?: (action: VisitAction) => void
  /** Why the main action can't be taken now (for example a telehealth visit that isn't checked in
   *  yet can't be started here, #639): the bar says so instead of showing the button. */
  unavailable?: string
  /** What still blocks Sign & finish, from the wrap-up checklist (for example another clinician's
   *  open draft, `other-draft-open`, #639). While any is listed, Sign & finish can't be pressed. */
  blockers?: readonly string[]
}

export function VisitStateBar({ initial, allowed, onAction, onShortcut, unavailable, blockers = [] }: VisitStateBarProps) {
  const [state, setState] = useState<VisitState>(initial)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState('')
  const action = mainAction(state, allowed)
  const main = unavailable ? null : action
  const blocked = main?.action === 'sign' && blockers.length > 0

  // The visit's state follows the server: a visit moved on from another screen shows its new state.
  useEffect(() => setState(initial), [initial])

  async function run() {
    if (!main || busy || blocked) return
    setBusy(true)
    let ok = false
    try {
      ok = await onAction(main.action)
    } catch {
      ok = false
    } finally {
      // A failed or thrown call always frees the button.
      setBusy(false)
    }
    if (!ok) return setSaid(`${main.label} didn’t go through. Try again.`)
    const next = nextState(state)
    setState(next)
    setSaid(`${VISIT_STATES.find((s) => s.state === next)!.label}.`)
  }

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const action = shortcutFor(ev)
      if (!action) return
      if (main && action === main.action) {
        ev.preventDefault()
        void run()
      } else if (onShortcut && action !== 'start' && action !== 'wrap-up' && action !== 'sign' && action !== 'next') {
        ev.preventDefault()
        onShortcut(action)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const at = VISIT_STATES.findIndex((s) => s.state === state)
  return (
    <div className="flex flex-wrap items-center gap-[12px]" data-visit-state={state}>
      <ol aria-label="Visit progress" className="flex flex-wrap items-center gap-[6px] text-[13px]">
        {VISIT_STATES.map((s, i) => (
          <li
            key={s.state}
            aria-current={i === at ? 'step' : undefined}
            className={cn('rounded-full px-[10px] py-[4px]', i === at ? 'bg-sh-accent-soft font-semibold text-sh-text' : 'text-sh-text-2')}
          >
            {s.label}
          </li>
        ))}
      </ol>
      {action && unavailable && <p className="ml-auto text-[14px] text-sh-text-2">{unavailable}</p>}
      {main && (
        <button
          type="button"
          onClick={() => void run()}
          disabled={busy || blocked}
          aria-describedby={blocked ? 'visit-blockers' : undefined}
          aria-keyshortcuts={main.keys ? main.keys.replace('Ctrl+Enter', 'Control+Enter Meta+Enter') : undefined}
          title={main.keys ? `${main.label} (${main.keys})` : main.label}
          className="ml-auto inline-flex min-h-[44px] items-center rounded-full bg-sh-accent px-[18px] text-[14px] font-semibold text-sh-accent-ink disabled:opacity-60"
        >
          {busy ? 'Working…' : main.label}
        </button>
      )}
      {blocked && (
        <ul id="visit-blockers" aria-label="Before you can sign" className="w-full list-disc pl-[20px] text-[14px] text-sh-text-2">
          {blockers.map((b) => (
            <li key={b}>{b}</li>
          ))}
        </ul>
      )}
      <p aria-live="polite" className="sr-only">
        {said}
      </p>
    </div>
  )
}
