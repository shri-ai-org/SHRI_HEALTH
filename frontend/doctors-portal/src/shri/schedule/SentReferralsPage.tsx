/**
 * #606 · Sent referrals — `/referrals` with the API and VITE_FEATURE_REFERRALS_API=on (Vimal,
 * #85 7948480538; provisional). The practice's outgoing referrals: patient, specialty, reason,
 * urgency, who referred and when, with a status filter; Mark scheduled, Mark completed and Cancel
 * (with a required note). The incoming triage queue (ReferralsPage) stays the sample screen until
 * an incoming-referrals contract exists.
 */
import { CalendarCheck, Check, Send, X } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { CodeableConcept, Referral, ReferralStatus, ReferralStatusUpdateStatus } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import { loadSentReferrals, moveReferral, nextStatuses, referralProblem, type SentReferralsPage as Page } from '../../../shri-health/referrals'
import { ScreenFrame } from '../app/ScreenFrame'
import { Select } from '../ui/forms'
import { Card, Icon, Pill, PillTag } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'
import type { Tone } from '../mocks/types'

type Filter = ReferralStatus | 'all'
type Load = { state: 'loading' } | { state: 'error'; message: string } | { state: 'ready'; page: Page }

const FILTERS: { key: Filter; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'sent', label: 'Sent' },
  { key: 'scheduled', label: 'Scheduled' },
  { key: 'completed', label: 'Completed' },
  { key: 'cancelled', label: 'Cancelled' },
]
const STATUS: Record<ReferralStatus, { label: string; tone: Tone }> = {
  sent: { label: 'Sent', tone: 'pend' },
  scheduled: { label: 'Scheduled', tone: 'norm' },
  completed: { label: 'Completed', tone: 'neu' },
  cancelled: { label: 'Cancelled', tone: 'neu' },
}
const URGENCY: Record<Referral['urgency'], string> = { routine: 'Routine', urgent: 'Urgent', asap: 'ASAP' }
const label = 'flex flex-col gap-[4px] text-[13px] font-semibold text-sh-text-2'

function conceptText(c: CodeableConcept): string {
  return c.text ?? c.codings?.find((x) => x.display)?.display ?? c.codings?.[0]?.code ?? 'Specialty not given'
}

export function SentReferralsPage() {
  const [filter, setFilter] = useState<Filter>('all')
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    setLoad({ state: 'loading' })
    loadSentReferrals(filter === 'all' ? undefined : filter).then(
      (page) => live && setLoad({ state: 'ready', page }),
      (e: unknown) => live && setLoad({ state: 'error', message: referralProblem(e) }),
    )
    return () => {
      live = false
    }
  }, [filter, attempt])

  const refresh = useCallback(() => setAttempt((a) => a + 1), [])
  const replace = (r: Referral) =>
    setLoad((l) => (l.state === 'ready' ? { state: 'ready', page: { ...l.page, items: l.page.items.map((x) => (x.id === r.id ? r : x)) } } : l))

  const count = load.state === 'ready' ? load.page.items.length : 0
  return (
    <ScreenFrame screenId="S-05-06" heading="Sent referrals" sub={load.state === 'ready' ? `${count} referral${count === 1 ? '' : 's'}${load.page.nextCursor ? ' (the newest 50)' : ''}` : 'Referrals this practice sent to specialists'}>
      <div className="flex max-w-[896px] flex-col gap-[16px]">
        <label className={`${label} max-w-[280px]`}>
          Status
          <Select value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
            {FILTERS.map((f) => (
              <option key={f.key} value={f.key}>
                {f.label}
              </option>
            ))}
          </Select>
        </label>

        {load.state === 'loading' && (
          <Card>
            <p role="status" className="text-[14px] text-sh-text-2">
              Loading referrals…
            </p>
          </Card>
        )}

        {load.state === 'error' && (
          <Card>
            <div className="flex flex-wrap items-center gap-[12px]">
              <p role="alert" className="text-[14px] text-sh-text">
                {load.message}
              </p>
              {load.message !== 'Not available for your role.' && (
                <Pill variant="control" size="lg" className="min-h-[44px]" onClick={refresh}>
                  Retry
                </Pill>
              )}
            </div>
          </Card>
        )}

        {load.state === 'ready' && load.page.items.length === 0 && (
          <Card className="items-center p-[40px] text-center">
            <span className="mx-auto mb-[12px] flex h-[48px] w-[48px] items-center justify-center rounded-full bg-sh-inner">
              <Icon icon={Send} size={20} className="text-sh-text-2" />
            </span>
            <p className="text-[16px] font-medium">{filter === 'all' ? 'No referrals sent yet.' : `No ${FILTERS.find((f) => f.key === filter)?.label.toLowerCase()} referrals.`}</p>
            <p className="mx-auto mt-[6px] max-w-[448px] text-[14px] text-sh-text-2">A referral sent from a visit shows here, with its status as the specialist's office books and sees the patient.</p>
          </Card>
        )}

        {load.state === 'ready' && load.page.items.length > 0 && (
          <ul aria-label="Sent referrals" className="flex flex-col gap-[12px]">
            {load.page.items.map((r) => (
              <ReferralCard key={r.id} referral={r} patientName={load.page.names[r.patientId]} onMoved={replace} onStale={refresh} />
            ))}
          </ul>
        )}
      </div>
    </ScreenFrame>
  )
}

function ReferralCard({ referral: r, patientName, onMoved, onStale }: { referral: Referral; patientName?: string; onMoved: (r: Referral) => void; onStale: () => void }) {
  const [cancelling, setCancelling] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const moves = nextStatuses(r.status)
  const status = STATUS[r.status]

  const move = async (to: ReferralStatusUpdateStatus) => {
    setBusy(true)
    setProblem(null)
    try {
      onMoved(await moveReferral(r, to, to === 'cancelled' ? note.trim() : undefined))
      setCancelling(false)
      setNote('')
    } catch (e) {
      const text = referralProblem(e)
      setProblem(text)
      if (text.startsWith('Someone else')) onStale()
    } finally {
      setBusy(false)
    }
  }

  const specialty = conceptText(r.specialty)
  return (
    <li>
      <Card titleSize="sm" title={`${patientName ?? 'Patient'} · ${specialty}`} right={<PillTag tone={status.tone}>{status.label}</PillTag>}>
        <div className="flex flex-col gap-[10px]">
          <p className="text-[14px]/[1.5] text-sh-text">{r.reason}</p>
          <p className="text-[13px] text-sh-text-2">
            {URGENCY[r.urgency]} · Referred by {r.referredBy.displayName}, {formatClinicDateTime(r.referredAt)}
            {r.statusUpdatedAt && r.status !== 'sent' ? ` · ${status.label} ${formatClinicDateTime(r.statusUpdatedAt)}` : ''}
          </p>
          {r.note && <p className="rounded-[12px] bg-sh-inner px-[12px] py-[8px] text-[13px] text-sh-text">{r.note}</p>}
          {cancelling && (
            <VoiceField id={`${r.id}-cancel-note`} label="Why is it cancelled?" required value={note} onChange={(v) => setNote(v)} maxLength={500} disabled={busy} />
          )}
          {problem && (
            <p role="alert" className="text-[13px] text-sh-text">
              {problem}
            </p>
          )}
          {moves.length > 0 && (
            <div className="flex flex-wrap justify-end gap-[8px]">
              {!cancelling && moves.includes('scheduled') && (
                <Pill variant="primary" size="lg" className="min-h-[44px]" icon={CalendarCheck} disabled={busy} onClick={() => void move('scheduled')}>
                  Mark scheduled
                </Pill>
              )}
              {!cancelling && moves.includes('completed') && (
                <Pill variant="primary" size="lg" className="min-h-[44px]" icon={Check} disabled={busy} onClick={() => void move('completed')}>
                  Mark completed
                </Pill>
              )}
              {cancelling ? (
                <>
                  <Pill variant="control" size="lg" className="min-h-[44px]" disabled={busy} onClick={() => setCancelling(false)}>
                    Keep referral
                  </Pill>
                  <Pill variant="crit" size="lg" className="min-h-[44px]" icon={X} disabled={busy || note.trim() === ''} onClick={() => void move('cancelled')}>
                    Cancel referral
                  </Pill>
                </>
              ) : (
                <Pill variant="control" size="lg" className="min-h-[44px]" disabled={busy} onClick={() => setCancelling(true)}>
                  Cancel…
                </Pill>
              )}
            </div>
          )}
        </div>
      </Card>
    </li>
  )
}
