/**
 * The consultation page's "Before signing" bar (#635 Stage 2; Vimal 7884905916 point 4): sticky at
 * the bottom of the visit column after Wrap up (from 1024 px; on a phone it sits after the note). Each chip names what is missing and jumps to its
 * card; blocking items first. It sits last in the column's flow, so at full
 * scroll the last card ends above it rather than under it (point 5). Below 1024 px, where the patient
 * bar's Sign & finish is a scroll away, the bar carries its own Sign and finish (QA 23 Dec).
 */
import { CircleAlert, CircleCheck, ListChecks, ShieldCheck } from 'lucide-react'

import type { WrapUpChecklist } from '../../../../src/api/generated/model'
import { beforeSigning, cardId } from '../../../shri-health/beforeSigning'
import { Icon, Pill } from '../ui/primitives'

function jump(card: string) {
  // Until every card is on the page (part 2), an item whose card isn't there goes to the note.
  const el = document.getElementById(card) ?? document.getElementById(cardId('note'))
  if (!el) return
  el.scrollIntoView({ block: 'start', behavior: 'smooth' })
  el.focus({ preventScroll: true })
}

export function BeforeSigningBar({ checklist, onSign, busy = false }: { checklist: WrapUpChecklist; onSign?: () => void; busy?: boolean }) {
  const { items, canSign } = beforeSigning(checklist)
  const blocking = items.filter((it) => it.blocking).length
  return (
    <section aria-label="Before signing" className="z-10 min-h-[64px] min-[1024px]:sticky min-[1024px]:bottom-0 flex flex-wrap items-center gap-[8px] rounded-[20px] bg-sh-card px-[16px] py-[10px] shadow-[0_-6px_18px_rgba(0,0,0,0.06)]">
      <Icon icon={ListChecks} size={16} className="text-sh-text-2" />
      <h2 className="text-[13px] font-semibold">Before signing</h2>
      {items.length === 0 ? (
        <span className="inline-flex items-center gap-[6px] text-[13px] text-sh-norm-fg"><Icon icon={CircleCheck} size={14} />Nothing missing</span>
      ) : (
        <ul className="flex flex-wrap items-center gap-[6px]">
          {items.map((it) => (
            <li key={it.key}>
              <button type="button" title={it.message} aria-description={it.message} onClick={() => jump(cardId(it.card))}
                className={
                  it.blocking
                    ? 'inline-flex min-h-[32px] items-center gap-[6px] rounded-full bg-sh-warn-bg px-[10px] text-[12.5px] font-medium text-sh-warn-fg max-[1023px]:min-h-[44px]'
                    : 'inline-flex min-h-[32px] items-center gap-[6px] rounded-full bg-sh-inner px-[10px] text-[12.5px] text-sh-text-2 max-[1023px]:min-h-[44px]'
                }>
                {it.blocking && <Icon icon={CircleAlert} size={13} />}
                {it.label}
              </button>
            </li>
          ))}
        </ul>
      )}
      <span className="ml-auto text-[12px] text-sh-text-2">
        {canSign ? (items.length ? `Ready to sign and finish. ${items.length === 1 ? 'The item listed is a reminder; it' : 'The items listed are reminders; they'} won't stop signing.` : 'Ready to sign and finish.') : `Fix the ${blocking === 1 ? 'marked item' : `${blocking} marked items`} to sign and finish.`}
      </span>
      {onSign && (
        <Pill variant="primary" size="lg" icon={ShieldCheck} className="h-[44px] w-full justify-center min-[1024px]:hidden" disabled={busy || !canSign} onClick={onSign}>
          Sign and finish
        </Pill>
      )}
    </section>
  )
}
