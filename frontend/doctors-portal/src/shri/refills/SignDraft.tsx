/**
 * SHRI_HEALTH: signing a refill draft from the "Draft, not signed" panel (Thulasi on #85, 3 Dec).
 * MD and APP only. The steps are the server's own rules: a pharmacy on the draft, a safety check on
 * this version, an override with a reason for each high alert, then Sign and send (If-Match and an
 * Idempotency-Key). Each refusal is said in plain words; a restricted chart says "Restricted chart";
 * a role that may not sign loses the flow. No mic on prescription fields (D126). Generated client only.
 */

import { ShieldAlert, ShieldCheck, Send } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { newIdempotencyKey } from '../../../../src/api/client'
import { searchPharmacies, type RxPharmacy } from '../../../shri-health/clinical'
import { signedInUser } from '../../../shri-health/opd'
import {
  alertsToOverride,
  blockers,
  choosePharmacy,
  overrideHighAlert,
  PROBLEM_TEXT,
  readSignable,
  runSafetyCheck,
  signDraft,
  type SignableDraft,
  type SignProblem,
} from '../../../shri-health/refillSign'
import { Alert } from '../ui/Alert'
import { Field, TextInput } from '../ui/forms'
import { Pill } from '../ui/primitives'

type Api = {
  read: typeof readSignable
  pharmacy: typeof choosePharmacy
  check: typeof runSafetyCheck
  override: typeof overrideHighAlert
  sign: typeof signDraft
  search: (q: string) => Promise<RxPharmacy[]>
}
const REAL: Api = { read: readSignable, pharmacy: choosePharmacy, check: runSafetyCheck, override: overrideHighAlert, sign: signDraft, search: searchPharmacies }

/** MD and APP may sign (D110); the server checks again. */
export const mayPrescribe = (): boolean => signedInUser()?.roles.some((r) => r === 'MD' || r === 'APP') ?? false

export function SignDraft({ prescriptionId, onSigned, api = REAL, prescriber = mayPrescribe() }: { prescriptionId: string; onSigned: () => void; api?: Api; prescriber?: boolean }) {
  const [draft, setDraft] = useState<SignableDraft | null>(null)
  const [problem, setProblem] = useState<SignProblem | null>(null)
  const [busy, setBusy] = useState(false)
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [query, setQuery] = useState('')
  const [found, setFound] = useState<RxPharmacy[]>([])
  const key = useRef<string | null>(null)
  const statusRef = useRef<HTMLDivElement>(null)

  const reread = useCallback(async () => {
    const r = await api.read(prescriptionId)
    if (r.ok) setDraft(r.value)
    else setProblem(r.problem)
  }, [api, prescriptionId])

  useEffect(() => {
    if (prescriber) void reread()
  }, [prescriber, reread])

  if (!prescriber || problem?.kind === 'forbidden') return null

  /** One step: run it, read the draft again, and say any refusal. */
  async function step(run: () => Promise<{ ok: boolean; problem?: SignProblem }>, after?: () => void) {
    setBusy(true)
    setProblem(null)
    const r = await run()
    if (!r.ok && r.problem) setProblem(r.problem)
    if (r.ok) after?.()
    if (r.problem?.kind !== 'restricted') await reread()
    setBusy(false)
    statusRef.current?.focus()
  }

  async function sign() {
    if (!draft) return
    key.current ??= newIdempotencyKey()
    setBusy(true)
    setProblem(null)
    const r = await api.sign(draft, key.current)
    setBusy(false)
    if (r.ok) {
      key.current = null
      onSigned()
      return
    }
    if (r.problem.kind !== 'error' && r.problem.kind !== 'rate-limited') key.current = null
    setProblem(r.problem)
    if (r.problem.kind === 'changed' || r.problem.kind === 'not-draft' || r.problem.kind === 'rules') await reread()
    statusRef.current?.focus()
  }

  const problemText = problem ? (problem.kind === 'rules' ? problem.reasons.join(' ') : PROBLEM_TEXT[problem.kind]) : null
  const left = draft ? blockers(draft) : []
  const toOverride = draft ? alertsToOverride(draft.rx.alerts) : []
  const id = `sign-${prescriptionId}`

  return (
    <section aria-labelledby={`${id}-title`} className="mt-[6px] flex flex-col gap-[10px] rounded-[14px] bg-sh-surface px-[12px] py-[10px]">
      <h4 id={`${id}-title`} className="text-[13px] font-semibold text-sh-text">
        Review and sign
      </h4>

      <div ref={statusRef} tabIndex={-1} className="outline-none">
        {problemText && <Alert tone={problem?.kind === 'restricted' ? 'crit' : 'warn'} title={problemText} />}
      </div>

      {draft && !draft.rx.pharmacyId && (
        <div className="flex flex-col gap-[6px]">
          <Field label="Pharmacy" htmlFor={`${id}-pharmacy`}>
            <TextInput
              id={`${id}-pharmacy`}
              value={query}
              placeholder="Pharmacy name, or ZIP such as 62704"
              onChange={(e) => {
                const q = e.target.value
                setQuery(q)
                void api.search(q).then(setFound, () => setFound([]))
              }}
            />
          </Field>
          {found.length > 0 && (
            <ul aria-label="Pharmacies found" className="flex flex-col gap-[4px]">
              {found.map((p) => (
                <li key={p.id}>
                  <Pill variant="ghost" size="md" disabled={busy} onClick={() => void step(() => api.pharmacy(draft, p.id), () => setFound([]))}>
                    {p.name} <span className="text-sh-text-3">{p.detail}</span>
                  </Pill>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {draft && (
        <Pill variant="control" size="md" icon={ShieldCheck} disabled={busy} className="self-start disabled:opacity-40" onClick={() => void step(() => api.check(draft.rx.id))}>
          {draft.rx.safetyCheckedAt ? 'Run the safety check again' : 'Run the safety check'}
        </Pill>
      )}

      {draft?.rx.safetyCheckedAt && draft.rx.alerts.length > 0 && (
        <ul aria-label="Safety alerts" className="flex flex-col gap-[8px]">
          {draft.rx.alerts.map((a) => {
            const open = toOverride.includes(a)
            return (
              <li key={a.id} className="flex flex-col gap-[4px] text-[13px] text-sh-text">
                <span className="flex items-start gap-[6px]">
                  <ShieldAlert size={14} aria-hidden className="mt-[2px] shrink-0" />
                  <span>
                    <span className="font-semibold">{a.severity === 'high' ? 'High' : a.severity === 'warning' ? 'Warning' : 'Note'}:</span> {a.message}
                    {a.override && <span className="text-sh-text-3"> · Overridden</span>}
                  </span>
                </span>
                {open && (
                  <span className="flex flex-wrap items-end gap-[6px]">
                    <Field label="Reason for overriding" htmlFor={`${id}-override-${a.id}`}>
                      <TextInput
                        id={`${id}-override-${a.id}`}
                        value={reasons[a.id] ?? ''}
                        maxLength={500}
                        onChange={(e) => setReasons({ ...reasons, [a.id]: e.target.value })}
                      />
                    </Field>
                    <Pill
                      variant="crit"
                      size="md"
                      disabled={busy || (reasons[a.id] ?? '').trim().length < 3}
                      className="disabled:opacity-40"
                      onClick={() => void step(() => api.override(a.id, (reasons[a.id] ?? '').trim()))}
                    >
                      Override
                    </Pill>
                  </span>
                )}
              </li>
            )
          })}
        </ul>
      )}

      {/* A check that found nothing says so, so the doctor knows it ran. */}
      {draft?.rx.safetyCheckedAt && draft.rx.alerts.length === 0 && <p className="text-[13px] text-sh-text-2">No safety alerts on this version of the draft.</p>}

      {draft && left.length > 0 && (
        <ul aria-label="Before signing" className="list-disc pl-[18px] text-[12px] text-sh-text-2">
          {left.map((b) => (
            <li key={b}>{b}</li>
          ))}
        </ul>
      )}

      {draft && (
        <Pill variant="accent" size="md" icon={Send} disabled={busy || left.length > 0} className="self-start disabled:opacity-40" onClick={() => void sign()}>
          Sign and send
        </Pill>
      )}
    </section>
  )
}
