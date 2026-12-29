/**
 * The consultation page's follow-up card (#635 Stage 2; Vimal 7884123226 point 4, D136): interval
 * chips ask for this visit's clinician's next free times, the first one that isn't an overbook is
 * preselected, all in the facility's time (D40). The chosen time is booked by Sign & finish, in the
 * same call; nothing is booked here. MD and APP only (the page shows it only to them).
 */
import { CalendarPlus } from 'lucide-react'
import { useState } from 'react'

import type { Slot } from '../../../../src/api/generated/model'
import { cardId } from '../../../shri-health/beforeSigning'
import { followUpChoice, INTERVALS, slotLabel, type FollowUpChoice, type Interval } from '../../../shri-health/followUpSlots'
import { Icon, Pill } from '../ui/primitives'
import { SECTION } from './sections'

type View = { kind: 'idle' } | { kind: 'loading'; interval: Interval } | { kind: 'error'; interval: Interval } | { kind: 'ready'; interval: Interval; choice: FollowUpChoice }

export function FollowUpCard({ encounterId, picked, onPick, readOnly }: { encounterId: string; picked: Slot | undefined; onPick: (slot: Slot | undefined) => void; readOnly?: boolean }) {
  const [view, setView] = useState<View>({ kind: 'idle' })
  // A signed visit books nothing more here (live test, 28 Dec): Sign & finish already booked its pick.
  if (readOnly)
    return (
      <section id={cardId('follow-up')} tabIndex={-1} aria-labelledby="follow-up-title" className={`h-full rounded-[20px] bg-sh-card p-[16px] text-sh-text ${SECTION}`}>
        <div className="mb-[6px] flex items-center gap-[10px]">
          <span className="grid size-[30px] place-items-center rounded-[10px] bg-sh-accent-soft text-sh-accent-ink"><Icon icon={CalendarPlus} size={16} /></span>
          <h2 id="follow-up-title" className="text-[14px] font-semibold">Follow-up</h2>
        </div>
        <p className="text-[13px] text-sh-text-2">
          {picked && view.kind === 'ready' ? <span className="font-semibold text-sh-text">Booked for {slotLabel(picked, view.choice.timeZone)}.</span> : 'This visit is signed.'} Book another visit from the patient's appointments.
        </p>
      </section>
    )

  async function choose(interval: Interval) {
    setView({ kind: 'loading', interval })
    try {
      const choice = await followUpChoice(encounterId, interval)
      setView({ kind: 'ready', interval, choice })
      onPick(choice.picked)
    } catch {
      setView({ kind: 'error', interval })
      onPick(undefined)
    }
  }

  const current = view.kind === 'idle' ? undefined : view.interval
  return (
    <section id={cardId('follow-up')} tabIndex={-1} aria-labelledby="follow-up-title" className={`h-full rounded-[20px] bg-sh-card p-[16px] text-sh-text ${SECTION}`}>
      <div className="mb-[10px] flex items-center gap-[10px]">
        <span className="grid size-[30px] place-items-center rounded-[10px] bg-sh-accent-soft text-sh-accent-ink"><Icon icon={CalendarPlus} size={16} /></span>
        <h2 id="follow-up-title" className="text-[14px] font-semibold">Follow-up</h2>
        {picked && <span className="ml-auto text-[12.5px] text-sh-text-2">Booked when you sign</span>}
      </div>
      <div role="group" aria-label="Come back in" className="flex flex-wrap gap-[6px]">
        {INTERVALS.map((i) => (
          <Pill key={i.key} variant={current?.key === i.key ? 'primary' : 'control'} size="sm" aria-pressed={current?.key === i.key} className="max-[1023px]:min-h-[44px]" onClick={() => void choose(i)}>
            {i.label}
          </Pill>
        ))}
      </div>
      {view.kind === 'loading' && <p role="status" className="mt-[10px] text-[13px] text-sh-text-2">Finding free times…</p>}
      {view.kind === 'error' && (
        <p role="alert" className="mt-[10px] text-[13px] text-sh-warn-fg">
          Free times could not be loaded.{' '}
          <button type="button" className="font-semibold underline max-[1023px]:min-h-[44px]" onClick={() => void choose(view.interval)}>Try again</button>
        </p>
      )}
      {view.kind === 'ready' && view.choice.slots.length === 0 && (
        <p className="mt-[10px] text-[13px] text-sh-text-2">No free times around {view.interval.label}. Choose another interval.</p>
      )}
      {view.kind === 'ready' && view.choice.slots.length > 0 && (
        <div role="radiogroup" aria-label="Follow-up time" className="mt-[10px] flex flex-wrap gap-[6px]">
          {view.choice.slots.map((slot) => {
            const on = picked?.startAt === slot.startAt
            return (
              <Pill key={slot.startAt} role="radio" aria-checked={on} variant={on ? 'primary' : 'inner'} size="sm" className="max-[1023px]:min-h-[44px]" onClick={() => onPick(slot)}>
                {slotLabel(slot, view.choice.timeZone)}{slot.overbook ? ' (overbook)' : ''}
              </Pill>
            )
          })}
        </div>
      )}
    </section>
  )
}
