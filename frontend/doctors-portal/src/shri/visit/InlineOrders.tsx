/**
 * Ordering entirely on the visit page (Vimal, 29 Dec): one search across lab and imaging tests,
 * referrals and the practice's order sets; what is added is listed as a draft, and one press signs and
 * sends the drafts, exactly as they are read back in the confirmation. A repeat of a test of the last 7
 * days asks why (the server's check). A draft added by mistake is removed with a reason, a signed order
 * is cancelled with one; nothing is deleted (D14). Same data layer and rules as the Orders screens.
 * The AI never orders: its suggestions only become drafts (D127).
 */
import { FlaskConical, Layers, Lock, RotateCw, ScanLine, Send, Sparkles, Trash2, Users, X, XCircle } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState } from 'react'

import type { Referral, ReferralSpecialty, ReferralUrgency } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import {
  cancellable,
  cancelReasonText,
  cancelSignedOrder,
  draftBody,
  draftOrder,
  loadOrdersOf,
  orderProblem,
  orderRights,
  PRIORITY_LABELS,
  problemText,
  readOrder,
  removeDraftOrder,
  signOrder,
  suggestedDraftIds,
  TRACKING_LABELS,
  type LabTest,
  type OrderView,
  type VisitOrders,
} from '../../../shri-health/labOrders'
import { orderSetsOn, searchAll } from '../../../shri-health/orderSets'
import { conceptText } from '../../../shri-health/overview'
import { sendReferral, visitReferrals } from '../../../shri-health/referrals'
import { CANCEL_REASONS } from '../logic/orders'
import { OrderSetPanel } from '../orders/OrderSetPanel'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Select } from '../ui/forms'
import { Icon, Pill, PillTag } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'
import { SuggestionChips } from './SuggestionChips'

const field = 'min-h-[36px] w-full min-w-0 rounded-[10px] bg-sh-control px-[10px] text-[13px] text-sh-text max-[1023px]:min-h-[44px]'
const caption = 'mb-[4px] block text-[12px] font-semibold text-sh-text-2'
const MAX_TEXT = 500

type Specialty = { code: ReferralSpecialty; name: string }
type Picked = { kind: 'test'; test: LabTest; imaging: boolean } | { kind: 'referral'; specialty: Specialty }
interface Results {
  tests: { test: LabTest; imaging: boolean }[]
  specialties: Specialty[]
  sets: { id: string; name: string }[]
}
const NOTHING: Results = { tests: [], specialties: [], sets: [] }

async function search(q: string): Promise<{ results: Results; problem?: string }> {
  const r = await searchAll(q)
  if (r.kind === 'problem') return { results: NOTHING, problem: problemText(r.problem) }
  const results: Results = { tests: [], specialties: [], sets: [] }
  for (const o of r.items) {
    if ((o.kind === 'laboratory' || o.kind === 'imaging') && o.id)
      results.tests.push({ imaging: o.kind === 'imaging', test: { id: o.id, name: o.display, providerName: o.kind === 'imaging' ? 'Imaging' : 'Lab', requiresFasting: false } })
    else if (o.kind === 'referral' && o.code) results.specialties.push({ code: o.code as ReferralSpecialty, name: o.display })
    else if (o.kind === 'order-set' && o.id && orderSetsOn()) results.sets.push({ id: o.id, name: o.display })
  }
  return { results }
}

/** At least `min` characters once anything is typed. */
const shortOf = (text: string, required: boolean) => (text.trim().length === 0 ? required : text.trim().length < 3)

export function InlineOrders({ patientId, encounterId, readOnly, onChanged }: { patientId: string; encounterId: string; readOnly: boolean; /** After anything here changed, so Before signing can be read again. */ onChanged?: () => void }) {
  const uid = useId()
  const rights = orderRights()
  const mayDraft = rights.draft && !readOnly
  const maySign = rights.sign && !readOnly
  const [state, setState] = useState<VisitOrders | null>(null)
  const [referrals, setReferrals] = useState<Referral[] | null>([])
  const [q, setQ] = useState('')
  const [found, setFound] = useState<{ q: string; results: Results; problem?: string } | null>(null)
  const [picked, setPicked] = useState<Picked | null>(null)
  const [setsOpen, setSetsOpen] = useState(false)
  const [setId, setSetId] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [signing, setSigning] = useState<{ order: OrderView; etag: string; key: string }[] | null>(null)
  const [leaving, setLeaving] = useState<OrderView | null>(null)
  const [busy, setBusy] = useState(false)
  const [dialogText, setDialogText] = useState('')

  const load = useCallback(async () => {
    const [orders, refs] = await Promise.all([loadOrdersOf(patientId, encounterId), visitReferrals(patientId, encounterId).catch(() => null)])
    setState(orders)
    setReferrals(refs)
  }, [patientId, encounterId])
  useEffect(() => {
    void load()
  }, [load])
  const changed = async (words: string) => {
    setNotice(words)
    await load()
    onChanged?.()
  }

  const query = q.trim()
  useEffect(() => {
    if (query.length < 2) return setFound(null)
    let current = true
    const t = window.setTimeout(() => void search(query).then((r) => current && setFound({ q: query, ...r })), 300)
    return () => {
      current = false
      window.clearTimeout(t)
    }
  }, [query])

  if (state === null) return <p role="status" className="text-[13px] text-sh-text-2">Reading the orders…</p>
  if (state.kind === 'problem') {
    if (state.problem.kind === 'forbidden')
      return (
        <p className="inline-flex items-center gap-[6px] text-[13px] text-sh-text-2">
          <Icon icon={Lock} size={14} />
          Not available for your role.
        </p>
      )
    return (
      <div role="alert" className="flex flex-wrap items-center gap-[10px] text-[13px] text-sh-text">
        {problemText(state.problem)}
        <Pill variant="control" size="sm" icon={RotateCw} onClick={() => void load()}>
          Try again
        </Pill>
      </div>
    )
  }

  const open = state.orders.filter((o) => o.tracking !== 'cancelled' && o.status !== 'entered-in-error')
  const drafts = open.filter((o) => o.tracking === 'draft')
  const suggested = suggestedDraftIds()

  /** Reads every draft first: the confirmation lists, and signs, exactly those versions. */
  async function askToSign(which: OrderView[]) {
    setBusy(true)
    setNotice('')
    setDialogText('')
    const read = await Promise.all(which.map((o) => readOrder(o.id)))
    setBusy(false)
    const bad = read.find((r) => r.kind === 'problem')
    if (bad?.kind === 'problem') return setNotice(problemText(bad.problem))
    setSigning(read.flatMap((r) => (r.kind === 'ok' ? [{ order: r.order, etag: r.etag, key: crypto.randomUUID() }] : [])))
  }

  async function sign() {
    if (!signing || busy) return
    setBusy(true)
    const left: typeof signing = []
    let problem = ''
    for (const s of signing) {
      const out = await signOrder(s.order.id, s.etag, s.key)
      if (out.kind === 'problem') {
        left.push(s)
        problem = `${s.order.display}: ${problemText(out.problem)}`
      }
    }
    setBusy(false)
    const sent = signing.length - left.length
    if (left.length > 0) {
      setSigning(null)
      return changed(`${sent > 0 ? `${sent} signed and sent. ` : ''}Not sent: ${problem}`)
    }
    setSigning(null)
    await changed(`${sent} ${sent === 1 ? 'order' : 'orders'} signed and sent.`)
  }

  const row = (o: OrderView) => {
    const draft = o.tracking === 'draft'
    return (
      <li key={o.id} className="flex flex-wrap items-center gap-x-[10px] gap-y-[4px] border-t border-sh-line py-[8px] first:border-t-0">
        <Icon icon={o.category === 'imaging' ? ScanLine : FlaskConical} size={14} className="shrink-0 text-sh-text-3" />
        <span className="min-w-0 flex-1 basis-[180px]">
          <span className="flex flex-wrap items-center gap-[6px]">
            <span className="text-[13px] font-semibold">{o.display}</span>
            {o.priority !== 'routine' && (
              <PillTag tone={o.priority === 'stat' ? 'crit' : 'warn'} size="xs">
                {PRIORITY_LABELS[o.priority]}
              </PillTag>
            )}
            <PillTag tone={draft ? 'pend' : o.tracking === 'error' ? 'crit' : o.tracking === 'resulted' ? 'norm' : 'neu'} size="xs">
              {TRACKING_LABELS[o.tracking]}
            </PillTag>
            {draft && suggested.has(o.id) && (
              <PillTag tone="pend" size="xs" icon={Sparkles}>
                Suggested by the assistant
              </PillTag>
            )}
          </span>
          {o.reason && <span className="block text-[12px] text-sh-text-2">Reason: {o.reason}</span>}
        </span>
        {draft && mayDraft && (
          <Pill variant="ghost" size="sm" icon={Trash2} aria-label={`Remove ${o.display}`} onClick={() => setLeaving(o)}>
            Remove
          </Pill>
        )}
        {rights.cancel && cancellable(o) && (
          <Pill variant="ghost" size="sm" icon={XCircle} aria-label={`Cancel ${o.display}`} onClick={() => setLeaving(o)}>
            Cancel order
          </Pill>
        )}
      </li>
    )
  }

  const results = found?.results ?? NOTHING
  const none = found && !found.problem && results.tests.length + results.specialties.length + results.sets.length === 0

  return (
    <>
      {mayDraft && <SuggestionChips encounterId={encounterId} kind="order" onAccepted={() => void changed('Added as a draft.')} />}
      {open.length === 0 && referrals?.length === 0 ? (
        <p className="text-[13px] text-sh-text-2">No orders for this visit yet.</p>
      ) : (
        <ul aria-label="Orders on this visit" className="flex flex-col">
          {open.map(row)}
          {referrals?.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-x-[10px] gap-y-[4px] border-t border-sh-line py-[8px] first:border-t-0">
              <Icon icon={Users} size={14} className="shrink-0 text-sh-text-3" />
              <span className="min-w-0 flex-1 basis-[180px]">
                <span className="flex flex-wrap items-center gap-[6px]">
                  <span className="text-[13px] font-semibold">Referral to {conceptText(r.specialty)}</span>
                  {r.urgency !== 'routine' && (
                    <PillTag tone="warn" size="xs">
                      {URGENCY[r.urgency]}
                    </PillTag>
                  )}
                  <PillTag tone="neu" size="xs">
                    {r.status === 'sent' ? `Sent ${formatClinicDateTime(r.referredAt)}` : r.status}
                  </PillTag>
                </span>
                <span className="block text-[12px] text-sh-text-2">Reason: {r.reason}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
      {referrals === null && (
        <p role="alert" className="text-[13px] text-sh-warn-fg">
          The referrals of this visit could not be read.{' '}
          <button type="button" className="font-semibold underline max-[1023px]:min-h-[44px]" onClick={() => void load()}>
            Try again
          </button>
        </p>
      )}
      {drafts.length > 0 && maySign && (
        <Pill variant="primary" size="lg" icon={Send} className="mt-[10px]" disabled={busy} onClick={() => void askToSign(drafts)}>
          Sign & send {drafts.length === 1 ? 'the order' : `${drafts.length} orders`}
        </Pill>
      )}
      {notice && (
        <p role="status" className="mt-[8px] text-[13px] text-sh-text">
          {notice}
        </p>
      )}

      {mayDraft && !picked && !setsOpen && (
        <div className="mt-[12px]">
          <label htmlFor={`${uid}-q`} className={caption}>
            Add a lab test, imaging{maySign ? ', a referral' : ''}{orderSetsOn() ? ' or an order set' : ''}
          </label>
          <div className="flex flex-wrap gap-[8px]">
            <input id={`${uid}-q`} type="search" autoComplete="off" placeholder="Type 2 or more letters" value={q} className={`${field} max-w-[440px] flex-1 basis-[200px]`} aria-controls={found ? `${uid}-found` : undefined} onChange={(e) => setQ(e.target.value)} />
            {orderSetsOn() && (
              <Pill variant="control" size="md" icon={Layers} onClick={() => setSetsOpen(true)}>
                Order sets
              </Pill>
            )}
          </div>
          {found?.problem && (
            <p role="alert" className="mt-[6px] text-[12px] text-sh-warn-fg">
              {found.problem}
            </p>
          )}
          {none && (
            <p role="status" className="mt-[6px] text-[13px] text-sh-text-2">
              Nothing matches “{found.q}”.
            </p>
          )}
          <ul id={`${uid}-found`} aria-label="Matching orders" className="mt-[6px] flex max-w-[560px] flex-col gap-[2px]">
            {results.sets.map((s) => (
              <Hit key={s.id} icon={Layers} name={s.name} what="Order set" onClick={() => { setSetsOpen(true); setSetId(s.id) }} />
            ))}
            {results.tests.slice(0, 8).map(({ test, imaging }) => (
              <Hit key={test.id} icon={imaging ? ScanLine : FlaskConical} name={test.name} what={test.providerName} onClick={() => setPicked({ kind: 'test', test, imaging })} />
            ))}
            {maySign &&
              results.specialties.map((s) => <Hit key={s.code} icon={Users} name={s.name} what="Referral" onClick={() => setPicked({ kind: 'referral', specialty: s })} />)}
          </ul>
        </div>
      )}

      {mayDraft && picked?.kind === 'test' && (
        <TestForm
          key={picked.test.id}
          uid={uid}
          test={picked.test}
          imaging={picked.imaging}
          patientId={patientId}
          encounterId={encounterId}
          onClose={() => setPicked(null)}
          onAdded={() => {
            setPicked(null)
            setQ('')
            void changed(`${picked.test.name} added as a draft.`)
          }}
        />
      )}
      {maySign && picked?.kind === 'referral' && (
        <ReferralForm
          key={picked.specialty.code}
          uid={uid}
          specialty={picked.specialty}
          patientId={patientId}
          encounterId={encounterId}
          onClose={() => setPicked(null)}
          onSent={() => {
            setPicked(null)
            setQ('')
            void changed(`Referral to ${picked.specialty.name} signed and sent.`)
          }}
        />
      )}
      {mayDraft && setsOpen && (
        <div className="mt-[12px] rounded-[16px] bg-sh-inner p-[4px]">
          <OrderSetPanel
            patientId={patientId}
            encounterId={encounterId}
            rights={rights}
            openSetId={setId}
            onOpenSet={setSetId}
            onDone={(signed) => {
              setSetsOpen(false)
              setSetId(null)
              setQ('')
              void changed(signed ? 'The order set is signed and sent.' : 'The order set was added as drafts.')
            }}
          />
          <Pill variant="ghost" size="md" icon={X} className="m-[4px]" onClick={() => { setSetsOpen(false); setSetId(null); void load() }}>
            Close order sets
          </Pill>
        </div>
      )}

      <ConfirmDialog
        open={signing !== null}
        title={signing?.length === 1 ? `Sign and send ${signing[0]!.order.display}?` : `Sign and send ${signing?.length ?? 0} orders?`}
        consequence="Each order is signed as shown here and sent. A signed order can be cancelled, not edited."
        confirmLabel={busy ? 'Signing…' : 'Sign & send'}
        confirmDisabled={busy}
        onConfirm={() => void sign()}
        onCancel={() => setSigning(null)}
      >
        <ul className="flex flex-col gap-[6px] text-[13px] text-sh-text">
          {signing?.map(({ order }) => (
            <li key={order.id}>
              <span className="font-semibold">{order.display}</span> · {PRIORITY_LABELS[order.priority]}
              {order.performerName && ` · ${order.performerName}`}
              {order.reason && <span className="block text-sh-text-2">Reason: {order.reason}</span>}
            </li>
          ))}
        </ul>
      </ConfirmDialog>
      {leaving && (
        <LeaveDialog
          key={leaving.id}
          order={leaving}
          text={dialogText}
          onText={setDialogText}
          onClose={() => { setLeaving(null); setDialogText('') }}
          onDone={(words) => { setLeaving(null); setDialogText(''); void changed(words) }}
        />
      )}
    </>
  )
}

const URGENCY: Record<ReferralUrgency, string> = { routine: 'Routine', urgent: 'Urgent', asap: 'As soon as possible' }

function Hit({ icon, name, what, onClick }: { icon: typeof Layers; name: string; what: string; onClick: () => void }) {
  return (
    <li>
      <button type="button" onClick={onClick} className="flex min-h-[40px] w-full items-center gap-[10px] rounded-[10px] px-[10px] py-[6px] text-left text-[13px] text-sh-text hover:bg-sh-hover-strong max-[1023px]:min-h-[44px]">
        <Icon icon={icon} size={14} className="shrink-0 text-sh-text-3" />
        <span className="min-w-0 flex-1">{name}</span>
        <span className="shrink-0 text-[12px] text-sh-text-2">{what}</span>
      </button>
    </li>
  )
}

/** The picked test: priority and reason, then Add. A repeat within 7 days asks why before it is added. */
function TestForm({ uid, test, imaging, patientId, encounterId, onClose, onAdded }: { uid: string; test: LabTest; imaging: boolean; patientId: string; encounterId: string; onClose: () => void; onAdded: () => void }) {
  const [priority, setPriority] = useState<OrderView['priority']>('routine')
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [again, setAgain] = useState('')
  const [repeat, setRepeat] = useState(false)
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  // One Idempotency-Key per body sent; a retry of the same body reuses it.
  const sent = useRef<{ body: string; key: string } | null>(null)
  const short = shortOf(reason, false) || shortOf(note, false) || (repeat && shortOf(again, true))

  async function add() {
    if (short) return setProblem(repeat && shortOf(again, true) ? 'Say why it is ordered again, in at least 3 characters.' : 'A reason or note needs at least 3 characters.')
    const input = { patientId, encounterId, testId: test.id, priority, reason, noteToPerformer: note, ...(repeat ? { duplicateOverrideReason: again } : {}) }
    const body = JSON.stringify(draftBody(input))
    if (sent.current?.body !== body) sent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    setProblem('')
    const out = await draftOrder(input, sent.current.key)
    setBusy(false)
    if (out.kind === 'done') return onAdded()
    if (out.problem.kind === 'duplicate') setRepeat(true)
    else setProblem(problemText(out.problem))
  }

  return (
    <section aria-label={`Order ${test.name}`} className="mt-[12px] flex flex-col gap-[10px] rounded-[16px] bg-sh-inner p-[12px]">
      <h3 className="text-[14px] font-semibold">{test.name}</h3>
      <div>
        <label htmlFor={`${uid}-priority`} className={caption}>
          Priority
        </label>
        <Select id={`${uid}-priority`} className="max-w-[200px]" value={priority} onChange={(e) => setPriority(e.target.value as OrderView['priority'])}>
          {(Object.keys(PRIORITY_LABELS) as OrderView['priority'][]).map((p) => (
            <option key={p} value={p}>
              {PRIORITY_LABELS[p]}
            </option>
          ))}
        </Select>
      </div>
      <VoiceField id={`${uid}-reason`} label="Reason (optional)" mic="flag" rows={2} value={reason} onChange={setReason} maxLength={MAX_TEXT} placeholder="Why it is ordered" />
      <VoiceField id={`${uid}-note`} label={`Note for the ${imaging ? 'imaging center' : 'lab'} (optional)`} mic="flag" rows={1} value={note} onChange={setNote} maxLength={MAX_TEXT} />
      {repeat && (
        <>
          <p role="alert" className="text-[13px]">
            {problemText({ kind: 'duplicate' })} Say why to order it again.
          </p>
          <VoiceField id={`${uid}-again`} label="Why order it again" mic="flag" rows={2} value={again} onChange={setAgain} maxLength={MAX_TEXT} required />
        </>
      )}
      {problem && (
        <p role="alert" className="text-[13px] text-sh-crit-fg">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-[8px]">
        <Pill variant="primary" size="lg" disabled={busy} onClick={() => void add()}>
          {busy ? 'Adding…' : repeat ? 'Order it again' : 'Add to this visit'}
        </Pill>
        <Pill variant="control" size="lg" onClick={onClose}>
          Cancel
        </Pill>
      </div>
    </section>
  )
}

/** A referral is signed and sent in one step (the contract has no draft of one), so its button says so. */
function ReferralForm({ uid, specialty, patientId, encounterId, onClose, onSent }: { uid: string; specialty: Specialty; patientId: string; encounterId: string; onClose: () => void; onSent: () => void }) {
  const [urgency, setUrgency] = useState<ReferralUrgency>('routine')
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const sent = useRef<{ body: string; key: string } | null>(null)

  async function send() {
    if (shortOf(reason, true)) return setProblem('Write the reason for the referral, in at least 3 characters.')
    const body = { patientId, encounterId, specialty: specialty.code, reason: reason.trim(), urgency, ...(note.trim() ? { note: note.trim() } : {}) }
    const text = JSON.stringify(body)
    if (sent.current?.body !== text) sent.current = { body: text, key: crypto.randomUUID() }
    setBusy(true)
    setProblem('')
    try {
      await sendReferral(body, sent.current.key)
      onSent()
    } catch (e) {
      setBusy(false)
      setProblem(problemText(orderProblem(e)))
    }
  }

  return (
    <section aria-label={`Refer to ${specialty.name}`} className="mt-[12px] flex flex-col gap-[10px] rounded-[16px] bg-sh-inner p-[12px]">
      <h3 className="text-[14px] font-semibold">Referral to {specialty.name}</h3>
      <div>
        <label htmlFor={`${uid}-urgency`} className={caption}>
          How soon
        </label>
        <Select id={`${uid}-urgency`} className="max-w-[220px]" value={urgency} onChange={(e) => setUrgency(e.target.value as ReferralUrgency)}>
          {(Object.keys(URGENCY) as ReferralUrgency[]).map((u) => (
            <option key={u} value={u}>
              {URGENCY[u]}
            </option>
          ))}
        </Select>
      </div>
      <VoiceField id={`${uid}-ref-reason`} label="Reason for the referral" mic="flag" rows={2} value={reason} onChange={setReason} maxLength={MAX_TEXT} required />
      <VoiceField id={`${uid}-ref-note`} label="Note for the specialist (optional)" mic="flag" rows={1} value={note} onChange={setNote} maxLength={MAX_TEXT} />
      {problem && (
        <p role="alert" className="text-[13px] text-sh-crit-fg">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-[8px]">
        <Pill variant="primary" size="lg" icon={Send} disabled={busy} onClick={() => void send()}>
          {busy ? 'Sending…' : 'Sign & send the referral'}
        </Pill>
        <Pill variant="control" size="lg" onClick={onClose}>
          Cancel
        </Pill>
      </div>
    </section>
  )
}

/** Taking an order back: a draft is marked entered-in-error, a signed one is cancelled; both keep the reason. */
function LeaveDialog({ order, text, onText, onClose, onDone }: { order: OrderView; text: string; onText: (t: string) => void; onClose: () => void; onDone: (words: string) => void }) {
  const draft = order.tracking === 'draft'
  const [choice, setChoice] = useState<string>(draft ? 'Ordered in error' : (CANCEL_REASONS[0] ?? ''))
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const reason = cancelReasonText(choice, note)
  const sent = useRef<{ body: string; key: string } | null>(null)

  async function go() {
    setBusy(true)
    onText('')
    const read = await readOrder(order.id)
    if (read.kind === 'problem') {
      setBusy(false)
      return onText(problemText(read.problem))
    }
    const body = `${read.etag}\n${reason}`
    if (sent.current?.body !== body) sent.current = { body, key: crypto.randomUUID() }
    const out = await (draft ? removeDraftOrder : cancelSignedOrder)(order.id, read.etag, reason, sent.current.key)
    setBusy(false)
    if (out.kind === 'problem') return onText(problemText(out.problem))
    onDone(draft ? `${order.display} removed.` : `${order.display} cancelled.`)
  }

  return (
    <ConfirmDialog
      open
      title={draft ? `Remove ${order.display}?` : `Cancel ${order.display}?`}
      consequence={draft ? 'The draft is marked as entered in error with your reason. It is never sent.' : 'The order is cancelled, not deleted: it stays on the record with your reason, and the lab is told.'}
      confirmLabel={busy ? 'Saving…' : draft ? 'Remove the draft' : 'Cancel this order'}
      confirmDisabled={busy || reason.length > MAX_TEXT}
      tone="destructive"
      onConfirm={() => void go()}
      onCancel={onClose}
    >
      <div className="flex flex-col gap-[12px]">
        <Select value={choice} onChange={(e) => setChoice(e.target.value)} aria-label="Reason">
          {CANCEL_REASONS.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </Select>
        <VoiceField id="visit-order-leave" label="Anything to add" mic="flag" rows={2} value={note} onChange={setNote} maxLength={MAX_TEXT - choice.length - 2} />
        {text && (
          <p role="alert" className="text-[13px] text-sh-text">
            {text}
          </p>
        )}
      </div>
    </ConfirmDialog>
  )
}
