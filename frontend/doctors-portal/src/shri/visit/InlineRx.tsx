/**
 * Prescribing entirely on the visit page (Vimal's live test, 28 Dec): add a drug, say how much, how
 * often and for how long; the quantity and the directions are worked out from those and can be changed;
 * alerts, the pharmacy and Sign and send are here too, so nothing leaves the visit or a live call.
 * It uses the same record, rules and server checks as the Prescriptions screen (shri-health/rx.ts).
 * D110: only MD and APP change or sign. D126: no mic on any prescription field.
 */
import { CircleAlert, Lock, OctagonAlert, Send, ShieldAlert, Signature, Trash2 } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'

import { useAudit } from '@/store/audit'
import { useCurrentStaff } from '@/store/session'
import { useUI } from '@/store/ui'

import { formatClinicDateTime } from '../../../shri-health/format'
import { useClinical, type RxLineEdit } from '../../../shri-health/clinical'
import { AS_NEEDED, FREQUENCIES, quantityFor, routeOf, ROUTES, writeDirections } from '../../../shri-health/directions'
import { noDose } from '../../../shri-health/doseSafety'
import { useFormulary } from '../../../shri-health/formulary'
import { signedInUser } from '../../../shri-health/opd'
import { useProblemsFor } from '../../../shri-health/record'
import { forget } from '../../../shri-health/resource'
import { basketFor, newLine, type BasketLine } from '../../../shri-health/rx'
import { PRN_CEILING_GAP } from '../logic/rx'
import { TRANSMISSION, PharmacyCard } from '../notes/PrescriptionPage'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Disclosure } from '../ui/Disclosure'
import { DualSignatureGate } from '../ui/gates'
import { IcdField } from '../ui/IcdPicker'
import { Icon, Pill, PillTag, Toggle } from '../ui/primitives'
import { SuggestionChips } from './SuggestionChips'

const field = 'min-h-[36px] w-full min-w-0 rounded-[10px] bg-sh-control px-[10px] text-[13px] text-sh-text max-[1023px]:min-h-[44px]'
const caption = 'mb-[4px] block text-[12px] font-semibold text-sh-text-2'
const NOT_CHOSEN = 'as prescribed'

/** The same words as the Prescriptions screen, except its rule number, which means nothing here. */
const gapWords = (gap: string) => (gap === PRN_CEILING_GAP ? 'Say the most the patient may take in 24 hours.' : gap)

export function InlinePrescriptions({ encounterId, readOnly, onChanged }: { encounterId: string; readOnly: boolean; /** After signing or removing, so Before signing can be read again. */ onChanged?: () => void }) {
  const uid = useId()
  const me = useCurrentStaff()
  const toast = useUI((s) => s.toast)
  const audit = useAudit((s) => s.record)
  const rec = useClinical((s) => s.rx)(encounterId)
  useClinical((s) => s.prescriptions[encounterId])
  const server = useClinical((s) => s.rxServer)
  const pharmacy = useClinical((s) => s.rxPharmacy[encounterId])
  const { addRxLine, editRxLine, removeRxLine, overrideHardStop, signRx, pollRxStatus } = useClinical.getState()
  const diagnoses = useProblemsFor(encounterId).filter((p) => p.status === 'Open' && p.leaf).map((p) => ({ code: p.icd10, label: p.label }))

  const [search, setSearch] = useState('')
  const [overriding, setOverriding] = useState<string | null>(null)
  const [asking, setAsking] = useState(false)
  const [signing, setSigning] = useState(false)
  const [showMissing, setShowMissing] = useState(false)
  const matches = useFormulary(search).slice(0, 5)
  const stopPoll = useRef<(() => void) | undefined>(undefined)
  useEffect(() => () => stopPoll.current?.(), [])

  const mayPrescribe = signedInUser()?.roles.some((r) => r === 'MD' || r === 'APP') ?? false
  // A signed visit is read only, whatever the prescription's own status (Vimal's audit, 8017699378).
  const editable = mayPrescribe && !readOnly && !signing
  const lines = basketFor([], rec, [])
  const signed = (l: BasketLine) => server[l.id]?.signed === true
  const pending = (l: BasketLine) => l.id.startsWith('pending:')
  const drafts = lines.filter((l) => !signed(l))
  const alert = drafts.find((l) => l.id === overriding && l.stop && !l.override)

  /** Everything that holds Sign back, in plain words. Empty: Sign may proceed. */
  const missing = drafts.flatMap((l) => [
    ...(pending(l) ? [`${l.drug}: still being saved.`] : []),
    ...(l.stop && !l.override ? [`${l.drug}: override the alert with your reason, or remove the drug.`] : []),
    ...l.gaps.map((g) => `${l.drug}: ${gapWords(g)}`),
  ])
  if (drafts.length > 0 && !pharmacy) missing.push('Choose the pharmacy.')
  const toCheck = drafts.flatMap((l) => l.doseWarnings.map((warning) => ({ drug: l.drug, warning })))

  function add(drug: string) {
    if (addRxLine(encounterId, { ...newLine(drug), dose: '', route: routeOf(drug) })) setSearch('')
  }

  /** Saves a change; the quantity follows the dose, how often and how long until the prescriber types their own. */
  function change(line: BasketLine, patch: RxLineEdit) {
    const now = quantityFor(line)
    const [route, ...how] = (patch.routeFrequency ?? line.routeFrequency).split(' · ')
    const next = quantityFor({ ...line, dose: patch.dose ?? line.dose, frequency: how.join(' · '), durationDays: patch.durationDays ?? line.durationDays })
    const follows = line.quantity === '' || line.quantity === now?.value
    editRxLine(encounterId, line.id, {
      ...patch,
      ...(patch.routeFrequency !== undefined ? { routeFrequency: [route, how.join(' · ')].join(' · ') } : {}),
      ...(patch.quantity === undefined && follows && (now || next) ? { quantity: next?.value ?? '', ...(next ? { quantityUnit: next.unit } : {}) } : {}),
    })
  }

  async function sign() {
    setAsking(false)
    if (missing.length > 0) return setShowMissing(true)
    setSigning(true)
    const count = drafts.length
    const done = await signRx({ encounterId, by: me.name, registrationNo: me.identifier })
    setSigning(false)
    if (!done) return
    setShowMissing(false)
    stopPoll.current?.()
    stopPoll.current = pollRxStatus(encounterId)
    audit({ event: 'RX.SIGNED', actor: me.name, actorId: me.id, subject: encounterId, detail: `${count} ${count === 1 ? 'item' : 'items'} signed on the visit page` })
    toast({ tone: 'success', title: count === 1 ? 'Prescription signed' : 'Prescriptions signed', detail: 'Sending to the pharmacy. Each one shows its status.' })
    onChanged?.()
  }

  return (
    <>
      {editable && <SuggestionChips encounterId={encounterId} kind="prescription" onAccepted={() => forget(`rx:${encounterId}`)} />}
      {lines.length === 0 ? (
        <p className="text-[13px] text-sh-text-2">No prescriptions for this visit yet.</p>
      ) : (
        <ul className="flex flex-col gap-[10px]">
          {lines.map((l) => (
            <Line
              key={l.id}
              line={l}
              foreign={foreignText(l, rec.added?.find((a) => a.id === l.id))}
              saving={pending(l)}
              signed={signed(l)}
              transmission={server[l.id]?.transmission}
              editable={editable && !signed(l)}
              diagnoses={diagnoses}
              onChange={(patch) => change(l, patch)}
              onOverride={() => setOverriding(l.id)}
              onRemove={() => {
                removeRxLine(encounterId, l.id)
                void useClinical.getState().rxServer[l.id]?.queue.then(() => onChanged?.())
              }}
            />
          ))}
        </ul>
      )}

      {mayPrescribe && !readOnly && (
        <div className="mt-[10px]">
          <label htmlFor={`${uid}-drug`} className={caption}>Add a drug</label>
          <input id={`${uid}-drug`} type="search" autoComplete="off" placeholder="Type 2 or more letters" value={search} disabled={signing} className={`${field} max-w-[440px]`}
            aria-controls={matches.length > 0 ? `${uid}-matches` : undefined} onChange={(e) => setSearch(e.target.value)} />
          {matches.length > 0 && (
            <ul id={`${uid}-matches`} aria-label="Matching drugs" className="mt-[6px] flex max-w-[440px] flex-col gap-[4px]">
              {matches.map((m) => (
                <li key={m.drug}>
                  <button type="button" className="w-full rounded-[10px] px-[10px] py-[6px] text-left text-[13px] text-sh-text hover:bg-sh-hover-strong max-[1023px]:min-h-[44px]" onClick={() => add(m.drug)}>{m.drug}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {!mayPrescribe && <p className="mt-[8px] inline-flex items-center gap-[6px] text-[12px] text-sh-text-2"><Icon icon={Lock} size={12} />Only an MD or APP can change prescriptions.</p>}

      {drafts.length > 0 && mayPrescribe && !readOnly && (
        <div className="mt-[12px] flex flex-col gap-[10px]">
          <PharmacyCard encounterId={encounterId} readOnly={signing} inCard />
          {showMissing && missing.length > 0 && (
            <div role="alert" className="rounded-[12px] bg-sh-warn-bg px-[12px] py-[8px] text-[13px] text-sh-warn-fg">
              <p className="font-semibold">Before you can sign</p>
              <ul className="mt-[4px] flex list-disc flex-col gap-[4px] pl-[18px]">{missing.map((m) => <li key={m}>{m}</li>)}</ul>
            </div>
          )}
          <Pill variant="primary" size="lg" icon={Signature} disabled={signing} className="self-start max-[1023px]:min-h-[44px] disabled:opacity-60" onClick={() => (missing.length > 0 ? setShowMissing(true) : setAsking(true))}>
            {signing ? 'Signing…' : 'Sign and send'}
          </Pill>
        </div>
      )}

      <DualSignatureGate
        reasonOnly
        open={alert !== undefined && editable}
        what={`You are prescribing ${alert?.drug ?? 'this drug'}. ${alert?.stop?.finding ?? ''}`.trim()}
        auditEvent={alert?.stop?.auditEvent ?? ''}
        prescriber={me.name}
        coSignerOptions={[]}
        onCancel={() => setOverriding(null)}
        onConfirm={(sig) => {
          if (!alert) return
          // The contract's override is the prescriber's own reason (overrideAlert, D97), sent as written.
          overrideHardStop({ encounterId, lineId: alert.id, reason: sig.reasonText, prescriber: me.name, coSigner: '', auditEvent: alert.stop?.auditEvent ?? '' })
          setOverriding(null)
        }}
      />

      <ConfirmDialog
        open={asking}
        title={drafts.length === 1 ? 'Sign and send this prescription?' : `Sign and send these ${drafts.length} prescriptions?`}
        consequence={`${drafts.length === 1 ? 'It is' : 'They are'} signed with your name and sent to ${pharmacy?.name ?? 'the pharmacy'}. This can’t be undone.`}
        confirmLabel={toCheck.length > 0 ? 'Sign anyway' : 'Sign and send'}
        onConfirm={() => void sign()}
        onCancel={() => setAsking(false)}
      >
        <ul className="flex flex-col gap-[6px] text-[13px] text-sh-text">
          {drafts.map((l) => <li key={l.id}><span className="font-semibold">{l.drug}</span><br />{directionsOf(l, foreignText(l, rec.added?.find((a) => a.id === l.id)))}. {l.quantity} {l.quantityUnit}, {l.refills} {l.refills === 1 ? 'refill' : 'refills'}.</li>)}
        </ul>
        {toCheck.length > 0 && (
          <div role="note" aria-label="Check the dose before signing" className="mt-[10px] rounded-[12px] bg-sh-warn-bg px-[12px] py-[8px] text-[13px] text-sh-warn-fg">
            <p className="font-semibold">Check the dose before signing</p>
            <ul className="mt-[4px] flex list-disc flex-col gap-[4px] pl-[18px]">{toCheck.map(({ drug, warning }) => <li key={`${drug}:${warning}`}>{drug}: {warning}</li>)}</ul>
          </div>
        )}
      </ConfirmDialog>
    </>
  )
}

/** Directions someone else wrote (an accepted suggestion, a refill): shown as they are until the boxes are filled in. */
function foreignText(l: BasketLine, saved?: { dose: string; instructions?: string }): string | undefined {
  return saved?.instructions && noDose(saved.dose) && l.instructions === saved.instructions ? saved.instructions : undefined
}

/** The line's directions as they will be sent. */
const directionsOf = (l: BasketLine, foreign?: string) => writeDirections({ dose: l.dose, route: l.route, frequency: l.frequency, durationDays: l.durationDays, refills: l.refills, maxDaily: l.prn ? l.maxDaily : undefined, extra: foreign ? undefined : l.instructions })

function Line({ line, foreign, saving, signed, transmission, editable, diagnoses, onChange, onOverride, onRemove }: {
  line: BasketLine
  foreign?: string
  saving: boolean
  signed: boolean
  transmission?: { status: string; updatedAt?: string; message?: string }
  editable: boolean
  diagnoses: { code: string; label: string }[]
  onChange: (patch: RxLineEdit) => void
  onOverride: () => void
  onRemove: () => void
}) {
  const id = useId()
  const directions = directionsOf(line, foreign)
  const blocked = Boolean(line.stop && !line.override)
  const frequency = line.frequency === NOT_CHOSEN ? '' : line.frequency
  const known = [...FREQUENCIES, ...AS_NEEDED]
  const sent = transmission && (TRANSMISSION[transmission.status] ?? { text: transmission.status, tone: 'neu' as const })
  const forDrug = <span className="sr-only">for {line.drug}</span>

  return (
    <li className={`rounded-[14px] p-[12px] text-[13px] ${blocked ? 'inset-ring-2 inset-ring-sh-crit' : 'inset-ring-1 inset-ring-sh-line-strong'}`}>
      <div className="flex flex-wrap items-center justify-between gap-[8px]">
        <p className="flex min-w-0 flex-wrap items-center gap-[6px] text-[14px] font-semibold text-sh-text">
          {line.drug}
          {saving ? <span className="text-[13px] font-normal text-sh-text-2">Saving…</span> : <PillTag tone={signed ? 'norm' : 'neu'} size="sm" icon={signed ? Lock : undefined}>{signed ? 'Signed' : 'Draft'}</PillTag>}
        </p>
        {editable && !saving && <Pill variant="ghost" size="sm" icon={Trash2} aria-label={`Remove ${line.drug}`} className="max-[1023px]:min-h-[44px]" onClick={onRemove}>Remove</Pill>}
      </div>

      {editable && (
        <>
          {foreign && noDose(line.dose) && <p className="mt-[6px] text-sh-text-2">Written so far: “{foreign}”. Fill in the boxes; they replace it.</p>}
          <div className="mt-[8px] grid grid-cols-1 gap-[8px] sm:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)_minmax(0,0.8fr)]">
            <div>
              <label htmlFor={`${id}-dose`} className={caption}>{ROUTES[line.route]?.verb ?? 'Take'}{' '}{forDrug}</label>
              <input id={`${id}-dose`} autoComplete="off" placeholder="1 tablet or 500 mg" value={noDose(line.dose) ? '' : line.dose} className={field} onChange={(e) => onChange({ dose: e.target.value })} />
            </div>
            <div>
              <label htmlFor={`${id}-often`} className={caption}>How often{' '}{forDrug}</label>
              <select id={`${id}-often`} value={frequency} className={field} onChange={(e) => onChange({ routeFrequency: `${line.route} · ${e.target.value}` })}>
                <option value="" disabled>Choose</option>
                {frequency && !known.includes(frequency) && <option value={frequency}>{frequency}</option>}
                <optgroup label="Regular">{FREQUENCIES.map((f) => <option key={f} value={f}>{f}</option>)}</optgroup>
                <optgroup label="As needed">{AS_NEEDED.map((f) => <option key={f} value={f}>{f}</option>)}</optgroup>
              </select>
            </div>
            <div>
              <label htmlFor={`${id}-days`} className={caption}>For how many days{' '}{forDrug}</label>
              <input id={`${id}-days`} inputMode="numeric" autoComplete="off" maxLength={3} placeholder="10" value={line.durationDays > 0 ? line.durationDays : ''} className={field}
                onChange={(e) => onChange({ durationDays: Number(e.target.value.replace(/\D/g, '')) })} />
            </div>
          </div>
          <div className="mt-[8px] grid grid-cols-3 gap-[8px]">
            <div>
              <label htmlFor={`${id}-qty`} className={caption}>Quantity{' '}{forDrug}</label>
              <input id={`${id}-qty`} inputMode="decimal" autoComplete="off" value={line.quantity} className={field} onChange={(e) => onChange({ quantity: e.target.value })} />
            </div>
            <div>
              <label htmlFor={`${id}-unit`} className={caption}>Unit{' '}{forDrug}</label>
              <input id={`${id}-unit`} maxLength={32} autoComplete="off" value={line.quantityUnit} className={field} onChange={(e) => onChange({ quantityUnit: e.target.value })} />
            </div>
            <div>
              <label htmlFor={`${id}-refills`} className={caption}>Refills{' '}{forDrug}</label>
              <select id={`${id}-refills`} value={String(line.refills)} className={field} onChange={(e) => onChange({ refills: Number(e.target.value) })}>
                {Array.from({ length: 12 }, (_, n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </div>
          </div>
          {line.prn && (
            <div className="mt-[8px] max-w-[260px]">
              <label htmlFor={`${id}-max`} className={caption}>No more than, in 24 hours{' '}{forDrug}</label>
              <input id={`${id}-max`} autoComplete="off" maxLength={40} placeholder="4 tablets" value={line.maxDaily} className={field} onChange={(e) => onChange({ maxDaily: e.target.value })} />
            </div>
          )}
          {/* The route RxNorm's name doesn't give (an injection) is asked for here, not hidden under More. */}
          {!ROUTES[line.route] && <RouteSelect id={`${id}-route`} line={line} onChange={onChange} />}
        </>
      )}

      {(directions || (!editable && line.instructions)) && (
        <p className="mt-[8px] text-sh-text"><span className="font-semibold">Directions:</span> {directions ?? line.instructions}</p>
      )}
      {!editable && line.quantity && <p className="mt-[2px] text-sh-text-2">{line.quantity} {line.quantityUnit} · {line.refills} {line.refills === 1 ? 'refill' : 'refills'}</p>}

      {line.stop && (
        <div role={blocked ? 'alert' : undefined} className="mt-[8px] flex flex-wrap items-start justify-between gap-[8px] rounded-[12px] bg-sh-crit-bg px-[10px] py-[8px] text-sh-crit-fg">
          <p className="min-w-0 flex-1 basis-[220px]">
            <Icon icon={blocked ? OctagonAlert : ShieldAlert} size={14} className="mr-[6px] inline align-[-2px]" />
            <span className="font-semibold">{line.stop.rule.replace(' — fixed rule', '')}:</span> {line.stop.finding}
            {line.override && <> <span className="font-semibold">Overridden:</span> {line.override.reason}</>}
          </p>
          {blocked && editable && <Pill variant="crit" size="sm" className="max-[1023px]:min-h-[44px]" onClick={onOverride}>Override with a reason</Pill>}
        </div>
      )}
      {line.doseWarnings.map((w) => <p key={w} role="note" className="mt-[8px] rounded-[12px] bg-sh-warn-bg px-[10px] py-[6px] text-sh-warn-fg"><span className="font-semibold">Check the dose:</span> {w}</p>)}
      {line.notes.map((n) => (
        <p key={n.id} role="note" className={`mt-[8px] flex gap-[6px] rounded-[12px] px-[10px] py-[6px] ${n.severity === 'warning' ? 'bg-sh-warn-bg text-sh-warn-fg' : 'bg-sh-inner text-sh-text-2'}`}>
          <Icon icon={CircleAlert} size={14} className="mt-[2px] shrink-0" />
          <span><span className="font-semibold">{n.title}:</span> {n.message} This doesn’t stop signing.</span>
        </p>
      ))}

      {signed && sent && (
        <p role="status" className="mt-[8px] flex flex-wrap items-center gap-[8px] text-sh-text-2">
          <PillTag tone={sent.tone} size="xs" icon={Send}>{sent.text}</PillTag>
          {transmission?.updatedAt && <span className="tabular-nums">{formatClinicDateTime(transmission.updatedAt)}</span>}
          {transmission?.message && <span>{transmission.message}</span>}
        </p>
      )}

      {editable && !saving && (
        <Disclosure label="More" className="mt-[4px]">
          <div className="flex flex-col gap-[10px] px-[10px] pb-[4px]">
            <IcdField id={`${id}-indication`} label="Indication (ICD-10, optional)" hint="Kept on this screen only; it isn’t sent to the pharmacy yet." value={line.indicationCode ? [line.indicationCode] : []} onChange={(v) => onChange({ indication: v[0] ?? null })} suggestions={diagnoses} />
            <label className="flex min-h-[36px] items-center gap-[10px]">
              <Toggle checked={line.substitutionAllowed} onChange={(v) => onChange({ substitutionAllowed: v })} label={`Substitution allowed for ${line.drug}`} />
              <span className="text-sh-text">Substitution allowed (the pharmacy may give a generic)</span>
            </label>
            {ROUTES[line.route] && <RouteSelect id={`${id}-route`} line={line} onChange={onChange} />}
            <div>
              <label htmlFor={`${id}-extra`} className={caption}>Add to the directions{' '}{forDrug}</label>
              <input id={`${id}-extra`} autoComplete="off" maxLength={200} placeholder="Take with food" value={foreign ? '' : (line.instructions ?? '')} className={field} onChange={(e) => onChange({ instructions: e.target.value })} />
            </div>
          </div>
        </Disclosure>
      )}
    </li>
  )
}

function RouteSelect({ id, line, onChange }: { id: string; line: BasketLine; onChange: (patch: RxLineEdit) => void }) {
  return (
    <div className="mt-[8px] max-w-[260px]">
      <label htmlFor={id} className={caption}>Route{' '}<span className="sr-only">for {line.drug}</span></label>
      <select id={id} value={ROUTES[line.route] ? line.route : ''} className={field} onChange={(e) => onChange({ routeFrequency: `${e.target.value} · ${line.frequency}` })}>
        <option value="" disabled>Choose</option>
        {Object.entries(ROUTES).map(([r, { words }]) => <option key={r} value={r}>{r === 'Inhaled' ? 'inhaled' : words}</option>)}
      </select>
    </div>
  )
}
