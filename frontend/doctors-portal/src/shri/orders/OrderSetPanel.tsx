/**
 * #635 W2 · Order sets on the visit's New order screen (shri-health/orderSets.ts), behind
 * VITE_FEATURE_ORDER_SETS. Pick a set, untick what isn't wanted, then one press: MD and APP
 * "Sign and send" (the set is applied as one batch of drafts, then the batch is signed once);
 * a role that may only draft saves the batch as drafts. A set's items repeating an order of the last
 * 7 days ask why before anything is created (all or none). Never sample data.
 */
import { ArrowLeft, Layers, ListChecks } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import type { OrderSet, OrderSetApply } from '../../../../src/api/generated/model'
import { PRIORITY_LABELS, problemText, type OrderProblem, type OrderRights, type OrderView } from '../../../shri-health/labOrders'
import {
  KIND_LABELS,
  applyBody,
  applySet,
  defaultPicks,
  listSets,
  readSet,
  signBatch,
  tickedItems,
  type BatchOutcome,
  type Pick,
  type SetList,
  type SetRead,
} from '../../../shri-health/orderSets'
import { EmptyState } from '../ui/EmptyState'
import { CheckboxRow, Select } from '../ui/forms'
import { Card, CountBubble, Icon, Pill } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'

const PRIORITIES = Object.keys(PRIORITY_LABELS) as OrderView['priority'][]
const MIN_TEXT = 3
const MAX_TEXT = 500

export interface OrderSetData {
  list: () => Promise<SetList>
  read: (orderSetId: string) => Promise<SetRead>
  apply: (orderSetId: string, body: OrderSetApply, idempotencyKey: string) => Promise<BatchOutcome>
  sign: (batchId: string, etag: string, idempotencyKey: string) => Promise<BatchOutcome>
}
export const REAL_SETS: OrderSetData = { list: listSets, read: readSet, apply: applySet, sign: signBatch }

/** The batch applied but not yet signed (a sign that failed keeps it, so a retry signs the same batch). */
interface Pending {
  batchId: string
  etag: string
  count: number
}

export function OrderSetPanel({
  patientId,
  encounterId,
  rights,
  openSetId,
  onOpenSet,
  onDone,
  data = REAL_SETS,
}: {
  patientId: string
  encounterId: string
  rights: OrderRights
  /** The set opened from the search, if any. */
  openSetId: string | null
  onOpenSet: (id: string | null) => void
  /** After the batch is saved (`signed` false) or signed and sent. */
  onDone: (signed: boolean) => void
  data?: OrderSetData
}) {
  const [sets, setSets] = useState<SetList | null>(null)
  const [set, setSet] = useState<SetRead | null>(null)
  const [picks, setPicks] = useState<Record<string, Pick>>({})
  const [overrides, setOverrides] = useState<Record<string, string>>({})
  const [repeats, setRepeats] = useState<string[]>([])
  const [problem, setProblem] = useState<OrderProblem | null>(null)
  const [pending, setPending] = useState<Pending | null>(null)
  const [busy, setBusy] = useState(false)
  const applied = useRef<{ body: string; key: string } | null>(null)
  const signKey = useRef<{ batchId: string; key: string } | null>(null)

  useEffect(() => {
    let live = true
    void data.list().then((r) => live && setSets(r))
    return () => {
      live = false
    }
  }, [data])

  useEffect(() => {
    setSet(null)
    setRepeats([])
    setOverrides({})
    setProblem(null)
    setPending(null)
    if (!openSetId) return
    let live = true
    void data.read(openSetId).then((r) => {
      if (!live) return
      setSet(r)
      if (r.kind === 'ok') setPicks(defaultPicks(r.set))
    })
    return () => {
      live = false
    }
  }, [data, openSetId])

  if (!openSetId) {
    return (
      <Card
        titleSize="sm"
        title={
          <span className="inline-flex items-center gap-[10px]">
            Order sets
            {sets?.kind === 'ok' && <CountBubble className="bg-sh-control">{sets.sets.length}</CountBubble>}
          </span>
        }
      >
        {sets === null && (
          <p role="status" className="text-[13px] text-sh-text-2">
            Loading order sets…
          </p>
        )}
        {sets?.kind === 'problem' &&
          (sets.problem.kind === 'forbidden' ? (
            <p className="text-[13px] text-sh-text-2">Your role can't use order sets.</p>
          ) : (
            <p role="alert" className="text-[13px] text-sh-text">
              {problemText(sets.problem)}
            </p>
          ))}
        {sets?.kind === 'ok' && sets.sets.length === 0 && <EmptyState compact icon={Layers} why="Your practice has no order sets yet. Search for a single test below." />}
        {sets?.kind === 'ok' && sets.sets.length > 0 && (
          <ul aria-label="Order sets" className="flex flex-col gap-[2px]">
            {sets.sets.map((s) => (
              <li key={s.id}>
                <button
                  type="button"
                  onClick={() => onOpenSet(s.id)}
                  className="flex min-h-[52px] w-full items-center gap-[12px] rounded-[14px] px-[12px] py-[8px] text-left transition-colors duration-150 hover:bg-sh-hover"
                >
                  <span className="inline-flex size-[36px] shrink-0 items-center justify-center rounded-[12px] bg-sh-inner text-sh-text-2">
                    <Icon icon={Layers} size={16} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-semibold text-sh-text">{s.name}</span>
                    <span className="block text-[12px] text-sh-text-3">
                      {s.itemCount} {s.itemCount === 1 ? 'item' : 'items'}
                      {s.description ? ` · ${s.description}` : ''}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    )
  }

  const back = (
    <Pill variant="control" size="xl" icon={ArrowLeft} onClick={() => onOpenSet(null)}>
      All sets
    </Pill>
  )

  if (set === null)
    return (
      <Card titleSize="sm" title="Order set" right={back}>
        <p role="status" className="text-[13px] text-sh-text-2">
          Loading the set…
        </p>
      </Card>
    )
  if (set.kind === 'problem')
    return (
      <Card titleSize="sm" title="Order set" right={back}>
        <p role="alert" className="text-[13px] text-sh-text">
          {set.problem.kind === 'forbidden' ? "Your role can't use order sets." : set.problem.kind === 'not-found' ? 'This order set is no longer available.' : problemText(set.problem)}
        </p>
      </Card>
    )

  const s: OrderSet = set.set
  const ticked = tickedItems(s, picks)
  const overrideError = (id: string): string | null => {
    const t = (overrides[id] ?? '').trim()
    if (t.length === 0) return 'Say why it is ordered again.'
    if (t.length < MIN_TEXT) return `At least ${MIN_TEXT} characters.`
    return null
  }
  const blocked = ticked.length === 0 || busy || repeats.some((id) => picks[id]?.on && overrideError(id))
  const signs = rights.sign
  const n = ticked.length
  const noun = n === 1 ? 'order' : 'orders'

  const signPending = async (p: Pending) => {
    if (signKey.current?.batchId !== p.batchId) signKey.current = { batchId: p.batchId, key: crypto.randomUUID() }
    const out = await data.sign(p.batchId, p.etag, signKey.current.key)
    if (out.kind === 'done') return onDone(true)
    setPending(p)
    setProblem(out.kind === 'problem' ? out.problem : { kind: 'error' })
  }

  const go = async () => {
    if (blocked) return
    setBusy(true)
    setProblem(null)
    if (pending) {
      await signPending(pending)
      setBusy(false)
      return
    }
    const body = applyBody(patientId, encounterId, s, picks, overrides)
    const text = JSON.stringify(body)
    if (applied.current?.body !== text) applied.current = { body: text, key: crypto.randomUUID() }
    const out = await data.apply(s.id, body, applied.current.key)
    if (out.kind === 'duplicate') {
      setRepeats(out.itemIds)
      setBusy(false)
      return
    }
    if (out.kind === 'problem') {
      setProblem(out.problem)
      setBusy(false)
      return
    }
    if (!signs) {
      setBusy(false)
      return onDone(false)
    }
    await signPending({ batchId: out.batch.id, etag: out.etag, count: out.batch.orders.length })
    setBusy(false)
  }

  const label = busy ? (signs ? 'Signing…' : 'Saving…') : pending ? 'Try signing again' : signs ? `Sign and send ${n} ${noun}` : `Save ${n} ${noun} as drafts`

  return (
    <Card titleSize="sm" title={s.name} right={back} headerClassName="flex-wrap">
      {s.description && <p className="-mt-[6px] mb-[10px] text-[13px] text-sh-text-2">{s.description}</p>}
      <ul aria-label={`Items of ${s.name}`} className="flex flex-col gap-[6px]">
        {s.items.map((item) => {
          const pick = picks[item.id] ?? { on: false, priority: item.defaultPriority }
          const repeat = repeats.includes(item.id) && pick.on
          const err = repeat ? overrideError(item.id) : null
          return (
            <li key={item.id} className="rounded-[14px] bg-sh-inner p-[4px]">
              <div className="flex flex-wrap items-center gap-x-[8px] gap-y-[4px]">
                <CheckboxRow
                  className="min-w-0 flex-1 basis-[240px]"
                  checked={pick.on}
                  disabled={busy || pending !== null}
                  onChange={(on) => setPicks((p) => ({ ...p, [item.id]: { ...pick, on } }))}
                >
                  <span className="block font-medium">{item.display}</span>
                  <span className="block text-[12px] text-sh-text-3">
                    {KIND_LABELS[item.kind]}
                    {item.instruction ? ` · ${item.instruction}` : ''}
                  </span>
                </CheckboxRow>
                <Select
                  aria-label={`Priority for ${item.display}`}
                  className="w-full shrink-0 sm:w-[150px]"
                  value={pick.priority}
                  disabled={!pick.on || busy || pending !== null}
                  onChange={(e) => setPicks((p) => ({ ...p, [item.id]: { ...pick, priority: e.target.value as OrderView['priority'] } }))}
                >
                  {PRIORITIES.map((p) => (
                    <option key={p} value={p}>
                      {PRIORITY_LABELS[p]}
                    </option>
                  ))}
                </Select>
              </div>
              {repeat && (
                <div className="flex flex-col gap-[6px] px-[10px] pb-[8px] pt-[4px]">
                  <p role="alert" className="text-[13px] text-sh-text">
                    {item.display} was ordered for this patient in the last 7 days. Say why it is ordered again, or untick it.
                  </p>
                  <VoiceField
                    id={`set-override-${item.id}`}
                    label={`Why order ${item.display} again`}
                    mic="flag"
                    rows={2}
                    value={overrides[item.id] ?? ''}
                    onChange={(v) => setOverrides((o) => ({ ...o, [item.id]: v }))}
                    maxLength={MAX_TEXT}
                    required
                  />
                  {err && <p className="text-[12px] text-sh-crit-fg">{err}</p>}
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {pending && (
        <p role="status" className="mt-[12px] text-[13px] text-sh-text-2">
          The {pending.count} {pending.count === 1 ? 'order is' : 'orders are'} saved as drafts on this visit but not signed yet.
        </p>
      )}
      {problem && (
        <p role="alert" className="mt-[12px] text-[13px] text-sh-text">
          {problemText(problem)}
        </p>
      )}
      <div className="mt-[14px] flex flex-wrap items-center justify-between gap-[10px]">
        <span className="inline-flex items-center gap-[8px] text-[13px] tabular-nums text-sh-text-2">
          <Icon icon={ListChecks} size={15} className="text-sh-text-3" />
          {n} of {s.items.length} ticked
        </span>
        <Pill variant="primary" size="xl" icon={Layers} disabled={blocked} onClick={() => void go()}>
          {label}
        </Pill>
      </div>
    </Card>
  )
}
