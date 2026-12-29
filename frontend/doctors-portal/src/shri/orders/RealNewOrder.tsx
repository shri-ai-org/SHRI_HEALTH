/**
 * S-09-01 · New order with the API (shri-health/labOrders.ts), behind VITE_FEATURE_LAB_ORDERS.
 * One lab test from the compendium becomes a draft on the visit (`:id` is the visit's ID); signing
 * it is a separate step on the orders list. A test ordered for the patient in the last 7 days is
 * refused until the clinician says why it is ordered again. Free text uses VoiceField under the
 * dictation flag (D126); the test and the priority get no mic. With VITE_FEATURE_ORDER_SETS the screen
 * also offers the practice's order sets (OrderSetPanel) and one search across every orderable (#635 W2).
 * Never sample data.
 */
import { FlaskConical, Layers, Lock } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import {
  PRIORITY_LABELS,
  draftBody,
  draftOrder,
  orderRights,
  problemText,
  readVisit,
  searchLabTests,
  type DraftInput,
  type DraftOutcome,
  type LabTest,
  type OrderProblem,
  type OrderRights,
  type OrderView,
  type TestSearch,
  type VisitRead,
  warmPatient,
} from '../../../shri-health/labOrders'
import { patientByAnyId } from '../../../shri-health/kit'
import { KIND_LABELS, orderSetsOn, searchAll } from '../../../shri-health/orderSets'
import { ScreenFrame } from '../app/ScreenFrame'
import { Select, TextInput } from '../ui/forms'
import { Card, Icon, Pill } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'
import { OrderSetPanel, REAL_SETS, type OrderSetData } from './OrderSetPanel'

const PRIORITIES = Object.keys(PRIORITY_LABELS) as OrderView['priority'][]
const MIN_TEXT = 3
const MAX_TEXT = 500

export interface NewOrderData {
  readVisit: (encounterId: string) => Promise<VisitRead>
  search: (q: string) => Promise<TestSearch>
  draft: (d: DraftInput, idempotencyKey: string) => Promise<DraftOutcome>
  /** The search across every orderable, used with order sets on. */
  searchAll?: (q: string) => Promise<Found>
}
const REAL: NewOrderData = { readVisit, search: searchLabTests, draft: draftOrder, searchAll: searchEverything }

/**
 * With order sets on (#635 W2), the one search covers every orderable: a lab or imaging test is
 * chosen as before, an order set opens in the set panel, and referrals and nurse instructions are
 * listed but placed elsewhere (their screens are not on this one yet).
 */
export type Found = TestSearch & { sets?: { id: string; name: string }[]; other?: { key: string; name: string; kind: string }[] }

export async function searchEverything(q: string): Promise<Found> {
  const r = await searchAll(q)
  if (r.kind === 'problem') return r
  const tests: LabTest[] = []
  const sets: { id: string; name: string }[] = []
  const other: { key: string; name: string; kind: string }[] = []
  for (const o of r.items) {
    if ((o.kind === 'laboratory' || o.kind === 'imaging') && o.id) tests.push({ id: o.id, name: o.display, providerName: KIND_LABELS[o.kind], ...(o.category ? { specimenType: o.category } : {}), requiresFasting: false })
    else if (o.kind === 'order-set' && o.id) sets.push({ id: o.id, name: o.display })
    else other.push({ key: `${o.kind}:${o.id ?? o.code ?? o.display}`, name: o.display, kind: KIND_LABELS[o.kind] })
  }
  return { kind: 'ok', tests, sets, other }
}

/** Free text that is set must be 3 to 500 characters (the contract's limits). */
function textProblem(v: string): string | null {
  const t = v.trim()
  if (t.length === 0) return null
  if (t.length < MIN_TEXT) return `At least ${MIN_TEXT} characters.`
  if (t.length > MAX_TEXT) return `At most ${MAX_TEXT} characters.`
  return null
}

export function RealNewOrderPage({
  data = REAL,
  rights = orderRights(),
  sets = orderSetsOn(),
  setData = REAL_SETS,
}: {
  data?: NewOrderData
  rights?: OrderRights
  /** Order sets and the search across every orderable (VITE_FEATURE_ORDER_SETS). */
  sets?: boolean
  setData?: OrderSetData
}) {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const back = `/encounter/${id}/orders`
  const [visit, setVisit] = useState<VisitRead | null>(null)
  const [q, setQ] = useState('')
  const [found, setFound] = useState<Found | null>(null)
  const [openSetId, setOpenSetId] = useState<string | null>(null)
  const [test, setTest] = useState<LabTest | null>(null)
  const [priority, setPriority] = useState<OrderView['priority']>('routine')
  const [reason, setReason] = useState('')
  const [note, setNote] = useState('')
  const [override, setOverride] = useState('')
  const [duplicate, setDuplicate] = useState(false)
  const [problem, setProblem] = useState<OrderProblem | null>(null)
  const [busy, setBusy] = useState(false)
  // One Idempotency-Key per body sent; a retry of the same body reuses it.
  const sent = useRef<{ body: string; key: string } | null>(null)

  useEffect(() => {
    let live = true
    void data.readVisit(id).then(async (v) => {
      if (v.kind === 'ok') await warmPatient(v.patientId)
      if (live) setVisit(v)
    })
    return () => {
      live = false
    }
  }, [data, id])

  useEffect(() => {
    const term = q.trim()
    if (term.length < 2) {
      setFound(null)
      return
    }
    let live = true
    const search = sets ? (data.searchAll ?? searchEverything) : data.search
    const t = setTimeout(() => void search(term).then((r) => live && setFound(r)), 300)
    return () => {
      live = false
      clearTimeout(t)
    }
  }, [data, q, sets])

  const sub = sets ? 'An order set, or one test saved as a draft on this visit' : 'One lab test, saved as a draft on this visit'
  const frame = (body: ReactNode, actionBar?: ReactNode) => (
    <ScreenFrame screenId="S-09-01" patient={visit?.kind === 'ok' ? patientByAnyId(visit.patientId) : undefined} heading="New order" sub={sub} actionBar={actionBar}>
      <div className="flex max-w-[720px] flex-col gap-[16px]">{body}</div>
    </ScreenFrame>
  )

  if (!rights.draft) return frame(<p className="text-[13px] text-sh-text-2">Your role can't place orders.</p>)
  if (visit === null) return frame(<p className="text-[13px] text-sh-text-2" role="status">Loading the visit…</p>)
  if (visit.kind === 'problem') {
    if (visit.problem.kind === 'restricted')
      return frame(
        <Card title="Restricted chart">
          <p className="flex items-center gap-[8px] text-[13px] text-sh-text-2">
            <Lock size={14} aria-hidden /> Open the patient's chart with break-glass access to order for this visit.
          </p>
        </Card>,
      )
    if (visit.problem.kind === 'forbidden') return frame(<p className="text-[13px] text-sh-text-2">Your role can't place orders.</p>)
    return frame(
      <p role="alert" className="text-[13px] text-sh-text">
        {problemText(visit.problem)}
      </p>,
    )
  }
  // A signed visit takes no new orders (live test, 28 Dec): no search and no Save as draft.
  if (visit.finished)
    return frame(
      <Card title="Visit signed">
        <p className="text-[13px] text-sh-text-2">This visit is signed, so no orders can be added to it.</p>
        <Pill variant="control" size="sm" className="mt-[10px] max-[1023px]:min-h-[44px]" onClick={() => navigate(back)}>Back to orders</Pill>
      </Card>,
    )
  const patientId = visit.patientId

  const reasonError = textProblem(reason)
  const noteError = textProblem(note)
  const overrideError = duplicate ? (override.trim() ? textProblem(override) : 'Say why the test is ordered again.') : null

  const save = async () => {
    if (!test || reasonError || noteError || overrideError || busy) return
    const input: DraftInput = {
      patientId,
      encounterId: id,
      testId: test.id,
      priority,
      reason,
      noteToPerformer: note,
      ...(duplicate ? { duplicateOverrideReason: override } : {}),
    }
    const body = JSON.stringify(draftBody(input))
    if (sent.current?.body !== body) sent.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    setProblem(null)
    const out = await data.draft(input, sent.current.key)
    setBusy(false)
    if (out.kind === 'done') {
      navigate(back)
      return
    }
    if (out.problem.kind === 'duplicate') setDuplicate(true)
    else setProblem(out.problem)
  }

  const choose = (t: LabTest) => {
    setTest(t)
    setDuplicate(false)
    setOverride('')
    setProblem(null)
  }

  const setPanel = sets && (
    <OrderSetPanel
      patientId={patientId}
      encounterId={id}
      rights={rights}
      openSetId={openSetId}
      onOpenSet={setOpenSetId}
      onDone={() => navigate(back)}
      data={setData}
    />
  )
  if (sets && openSetId)
    return frame(
      setPanel,
      <div className="flex flex-wrap justify-end gap-[8px]">
        <Pill variant="control" size="xl" onClick={() => navigate(back)}>
          Cancel
        </Pill>
      </div>,
    )

  return frame(
    <>
      {setPanel}
      <Card titleSize="sm" title={sets ? 'Search everything' : 'What to order'}>
        <TextInput
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label={sets ? 'Search tests, imaging, referrals and order sets' : 'Search lab tests'}
          placeholder={sets ? 'Search tests, imaging, referrals, order sets…' : 'Search lab tests…'}
          autoComplete="off"
        />
        {found?.kind === 'problem' && (
          <p role="alert" className="mt-[10px] text-[13px] text-sh-text">
            {problemText(found.problem)}
          </p>
        )}
        {found?.kind === 'ok' && (
          <ul className="mt-[10px] flex flex-col gap-[2px]" aria-label={sets ? 'Search results' : 'Lab tests'}>
            {found.tests.length === 0 && !found.sets?.length && !found.other?.length && (
              <li className="px-[12px] py-[10px] text-[13px] text-sh-text-3">
                {sets ? 'Nothing matches' : 'No lab test matches'} “{q.trim()}”.
              </li>
            )}
            {found.sets?.map((s) => (
              <li key={s.id}>
                <button
                  type="button"
                  onClick={() => setOpenSetId(s.id)}
                  className="flex min-h-[44px] w-full items-center gap-[10px] rounded-[12px] px-[12px] py-[8px] text-left transition-colors duration-150 hover:bg-sh-hover"
                >
                  <Icon icon={Layers} size={14} className="shrink-0 text-sh-text-3" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] text-sh-text">{s.name}</span>
                    <span className="block text-[12px] text-sh-text-3">Order set</span>
                  </span>
                </button>
              </li>
            ))}
            {found.tests.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => choose(t)}
                  aria-pressed={test?.id === t.id}
                  className="flex min-h-[44px] w-full items-center gap-[10px] rounded-[12px] px-[12px] py-[8px] text-left transition-colors duration-150 hover:bg-sh-hover aria-pressed:bg-sh-inner"
                >
                  <Icon icon={FlaskConical} size={14} className="shrink-0 text-sh-text-3" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] text-sh-text">{t.name}</span>
                    <span className="block text-[12px] text-sh-text-3">
                      {[t.providerName, t.specimenType, t.requiresFasting ? 'Fasting' : undefined].filter(Boolean).join(' · ')}
                    </span>
                  </span>
                </button>
              </li>
            ))}
            {found.other?.map((o) => (
              <li key={o.key} className="flex min-h-[44px] items-center gap-[10px] px-[12px] py-[8px]">
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[14px] text-sh-text-2">{o.name}</span>
                  <span className="block text-[12px] text-sh-text-3">{o.kind} · not ordered from this screen yet</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {test && (
        <Card titleSize="sm" title={test.name}>
          <div className="flex flex-col gap-[12px]">
            <label className="flex flex-col gap-[4px] text-[13px] font-semibold text-sh-text-2">
              Priority
              <Select value={priority} onChange={(e) => setPriority(e.target.value as OrderView['priority'])}>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_LABELS[p]}
                  </option>
                ))}
              </Select>
            </label>
            <VoiceField id="order-reason" label="Reason (optional)" mic="flag" rows={2} value={reason} onChange={setReason} maxLength={MAX_TEXT} placeholder="Why it is ordered…" />
            {reasonError && <p className="text-[12px] text-sh-crit-fg">{reasonError}</p>}
            <VoiceField id="order-note" label="Note for the lab (optional)" mic="flag" rows={2} value={note} onChange={setNote} maxLength={MAX_TEXT} placeholder="Anything the lab should know…" />
            {noteError && <p className="text-[12px] text-sh-crit-fg">{noteError}</p>}
            {duplicate && (
              <div className="flex flex-col gap-[8px] rounded-[12px] bg-sh-inner p-[12px]">
                <p role="alert" className="text-[13px] text-sh-text">
                  {problemText({ kind: 'duplicate' })} Say why it is ordered again to go ahead.
                </p>
                <VoiceField id="order-override" label="Why order it again" mic="flag" rows={2} value={override} onChange={setOverride} maxLength={MAX_TEXT} required />
                {overrideError && <p className="text-[12px] text-sh-crit-fg">{overrideError}</p>}
              </div>
            )}
            {problem && (
              <p role="alert" className="text-[13px] text-sh-text">
                {problemText(problem)}
              </p>
            )}
          </div>
        </Card>
      )}
    </>,
    <div className="flex flex-wrap justify-end gap-[8px]">
      <Pill variant="control" size="xl" onClick={() => navigate(back)}>
        Cancel
      </Pill>
      {/* With order sets on, the single-test save shows once a test is chosen; the set has its own button. */}
      {(!sets || test) && (
        <Pill variant="primary" size="xl" disabled={!test || busy || Boolean(reasonError || noteError || overrideError)} onClick={() => void save()}>
          {busy ? 'Saving…' : duplicate ? 'Order again anyway' : 'Save as draft'}
        </Pill>
      )}
    </div>,
  )
}
