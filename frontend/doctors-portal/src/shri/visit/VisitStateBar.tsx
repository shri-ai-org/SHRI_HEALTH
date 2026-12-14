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
}

export function VisitStateBar({ initial, allowed, onAction, onShortcut }: VisitStateBarProps) {
  const [state, setState] = useState<VisitState>(initial)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState('')
  const main = mainAction(state, allowed)

  async function run() {
    if (!main || busy) return
    setBusy(true)
    const ok = await onAction(main.action)
    setBusy(false)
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
      {main && (
        <button
          type="button"
          onClick={() => void run()}
          disabled={busy}
          aria-keyshortcuts={main.keys ? main.keys.replace('Ctrl+Enter', 'Control+Enter Meta+Enter') : undefined}
          title={main.keys ? `${main.label} (${main.keys})` : main.label}
          className="ml-auto inline-flex min-h-[44px] items-center rounded-full bg-sh-accent px-[18px] text-[14px] font-semibold text-sh-accent-ink disabled:opacity-60"
        >
          {busy ? 'Working…' : main.label}
        </button>
      )}
      <p aria-live="polite" className="sr-only">
        {said}
      </p>
    </div>
  )
}
