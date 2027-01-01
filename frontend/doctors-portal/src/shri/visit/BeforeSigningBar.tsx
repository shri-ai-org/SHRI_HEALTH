/**
 * The visit page's "Before signing" bar (#635 Stage 2; Vimal 7884905916 point 4): last on the page
 * once Sign and finish or Wrap up has been pressed, held at the foot of the window from 1024 px. Each
 * chip names what is missing and jumps to its card, blocking items first; Sign and finish is beside
 * them. While something blocks, Check again reads the list anew after the doctor has fixed it.
 */
import { CircleAlert, CircleCheck, ListChecks, RefreshCw, ShieldCheck } from 'lucide-react'

import type { WrapUpChecklist } from '../../../../src/api/generated/model'
import { beforeSigning } from '../../../shri-health/beforeSigning'
import { Icon, Pill } from '../ui/primitives'
import { jumpTo } from './sections'

/** Where Sign and finish lands when something still blocks. */
export const BEFORE_SIGNING = 'visit-before-signing'

export function BeforeSigningBar({ checklist, onSign, onCheckAgain, busy = false }: { checklist: WrapUpChecklist; onSign?: () => void; onCheckAgain?: () => void; busy?: boolean }) {
  const { items, canSign } = beforeSigning(checklist)
  const blocking = items.filter((it) => it.blocking).length
  return (
    <section id={BEFORE_SIGNING} tabIndex={-1} aria-label="Before signing" className="z-10 outline-none focus-visible:ring-2 focus-visible:ring-sh-accent min-h-[64px] min-[1024px]:sticky min-[1024px]:bottom-[8px] min-[1024px]:pr-[104px] flex flex-wrap items-center gap-[8px] rounded-[20px] bg-sh-card px-[16px] py-[10px] shadow-[0_-6px_18px_rgba(0,0,0,0.06)]">
      <Icon icon={ListChecks} size={16} className="text-sh-text-2" />
      <h2 className="text-[13px] font-semibold">Before signing</h2>
      {items.length === 0 ? (
        <span className="inline-flex items-center gap-[6px] text-[13px] text-sh-norm-fg"><Icon icon={CircleCheck} size={14} />Nothing missing</span>
      ) : (
        <ul className="flex flex-wrap items-center gap-[6px]">
          {items.map((it) => (
            <li key={it.key}>
              <button type="button" title={it.message} aria-description={it.message} onClick={() => jumpTo(it.card)}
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
      {!canSign && onCheckAgain && (
        <Pill variant="control" size="lg" icon={RefreshCw} className="h-[44px] justify-center max-[1023px]:w-full" disabled={busy} onClick={onCheckAgain}>
          Check again
        </Pill>
      )}
      {onSign && (
        <Pill variant="primary" size="lg" icon={ShieldCheck} className="h-[44px] justify-center max-[1023px]:w-full" disabled={busy || !canSign} onClick={onSign}>
          Sign and finish
        </Pill>
      )}
    </section>
  )
}
