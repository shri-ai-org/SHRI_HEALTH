/**
 * W17 slice 3 (#635): the visit column's tabs, Note | Orders | Rx | Plan. One panel shows at a
 * time; the others keep their state hidden, so switching tabs never loses a draft. Keyboard as the
 * WAI tabs pattern: Left/Right move between tabs, Home/End jump to the ends, Tab moves into the
 * panel. A tab the role may not use is left out (Vimal's decisions on #635: hidden, not an error);
 * a tab whose panel isn't built yet says "Work in progress", as the shared screen does.
 */

import { Construction } from 'lucide-react'
import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import { cn } from '../lib/cn'
import { EmptyState } from '../ui/EmptyState'

export type VisitTabKey = 'note' | 'orders' | 'rx' | 'plan'

export const VISIT_TABS: readonly { key: VisitTabKey; label: string; why: string }[] = [
  { key: 'note', label: 'Note', why: 'This feature is work in progress. The visit note (SOAP, with the mic) will appear here.' },
  { key: 'orders', label: 'Orders', why: 'This feature is work in progress. Order sets, order search and nurse messages will appear here.' },
  { key: 'rx', label: 'Rx', why: 'This feature is work in progress. Prescriptions with their rule checks will appear here.' },
  { key: 'plan', label: 'Plan', why: 'This feature is work in progress. Patient instructions and the follow-up will appear here.' },
]

export interface VisitTabsProps {
  /** The tabs this role may use, in order; the others are left out. */
  available: readonly VisitTabKey[]
  /** Each tab's panel; a tab without one says "Work in progress". */
  panels: Partial<Record<VisitTabKey, ReactNode>>
  initial?: VisitTabKey
}

export function VisitTabs({ available, panels, initial }: VisitTabsProps) {
  const tabs = VISIT_TABS.filter((t) => available.includes(t.key))
  const [current, setCurrent] = useState<VisitTabKey | undefined>(initial && available.includes(initial) ? initial : tabs[0]?.key)
  const base = useId()
  const refs = useRef(new Map<VisitTabKey, HTMLButtonElement>())
  if (tabs.length === 0 || !current) return null

  function move(ev: KeyboardEvent<HTMLButtonElement>) {
    const at = tabs.findIndex((t) => t.key === current)
    const to =
      ev.key === 'ArrowRight' ? (at + 1) % tabs.length : ev.key === 'ArrowLeft' ? (at - 1 + tabs.length) % tabs.length : ev.key === 'Home' ? 0 : ev.key === 'End' ? tabs.length - 1 : -1
    if (to < 0) return
    ev.preventDefault()
    const key = tabs[to]!.key
    setCurrent(key)
    refs.current.get(key)?.focus()
  }

  return (
    <div className="flex min-w-0 flex-col gap-[12px]">
      <div role="tablist" aria-label="Visit" className="flex flex-wrap gap-[6px]">
        {tabs.map((t) => (
          <button
            key={t.key}
            ref={(el) => {
              if (el) refs.current.set(t.key, el)
              else refs.current.delete(t.key)
            }}
            type="button"
            role="tab"
            id={`${base}-tab-${t.key}`}
            aria-selected={t.key === current}
            aria-controls={`${base}-panel-${t.key}`}
            tabIndex={t.key === current ? 0 : -1}
            onClick={() => setCurrent(t.key)}
            onKeyDown={move}
            className={cn(
              'inline-flex min-h-[40px] items-center rounded-full px-[14px] text-[14px] font-semibold',
              t.key === current ? 'bg-sh-accent-soft text-sh-text' : 'text-sh-text-2 hover:bg-sh-hover hover:text-sh-text',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tabs.map((t) => (
        <div key={t.key} role="tabpanel" id={`${base}-panel-${t.key}`} aria-labelledby={`${base}-tab-${t.key}`} hidden={t.key !== current} className="min-w-0">
          {panels[t.key] ?? (
            <section aria-label="Work in progress">
              <EmptyState icon={Construction} why={t.why} compact />
            </section>
          )}
        </div>
      ))}
    </div>
  )
}

/** The tabs a role may use: MD and APP all four; RN the note and the plan (it documents, it
 *  doesn't prescribe or order); anyone else none. */
export function visitTabsFor(roles: readonly string[]): VisitTabKey[] {
  if (roles.some((r) => r === 'MD' || r === 'APP')) return ['note', 'orders', 'rx', 'plan']
  if (roles.includes('RN')) return ['note', 'plan']
  return []
}
