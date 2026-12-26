/**
 * #635 W9 · Procedure note and consent in the visit workspace (shri-health/procedureNote.ts), behind
 * VITE_FEATURE_PROCEDURE_NOTE, for MD and APP. Two steps on one card: the patient signs the consent
 * on screen ("Patient signed" uploads the signed form, records the consent and starts the note), then
 * the clinician records ASA class, sedation and the medicines given (doses typed, never dictated,
 * D126), writes the note's sections, and signs once. Never sample data.
 */
import { CheckCircle2, ClipboardSignature, Plus, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'

import type { Consent, ProcedureDetails } from '../../../../src/api/generated/model'
import { formatClinicDateTime } from '../../../shri-health/format'
import {
  ASA_CLASSES,
  SEDATION_LABELS,
  consentStatement,
  detailsBody,
  procedureProblemText,
  renderSignedForm,
  saveAndSign,
  signConsent,
  startProcedureNote,
  type MedicineGiven,
  type Outcome,
  type ProcedureDraft,
  type ProcedureProblem,
  type SignedHow,
} from '../../../shri-health/procedureNote'
import { useCurrentStaff } from '@/store/session'
import { Select, TextInput } from '../ui/forms'
import { Card, Icon, Pill } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'
import { SignaturePad } from './SignaturePad'

export interface ProcedureData {
  render: (procedure: string, signature: HTMLCanvasElement, signedAtLabel: string, how: SignedHow) => Promise<Blob>
  consent: (patientId: string, form: Blob, signedAt: string, idempotencyKey: string) => Promise<Outcome<Consent>>
  start: (encounterId: string, idempotencyKey: string) => Promise<Outcome<ProcedureDraft>>
  sign: (draft: ProcedureDraft, details: ProcedureDetails, sections: Record<string, string>) => Promise<Outcome<null> & { etag?: string }>
}
const REAL: ProcedureData = { render: renderSignedForm, consent: signConsent, start: startProcedureNote, sign: saveAndSign }

const label = 'flex flex-col gap-[4px] text-[13px] font-semibold text-sh-text-2'

export function ProcedureCard({ encounterId, patientId, data = REAL, canAdd = true }: { encounterId: string; patientId: string; data?: ProcedureData; canAdd?: boolean }) {
  // Most visits have no procedure: the card asks for one only once the clinician adds it.
  const [added, setAdded] = useState(false)
  const [procedure, setProcedure] = useState('')
  const [signature, setSignature] = useState<HTMLCanvasElement | null>(null)
  // A typed-name signature is an alternative to the drawn one (Vimal, 23 Dec): it needs the agreement box.
  const [typedName, setTypedName] = useState(false)
  const [agreed, setAgreed] = useState(false)
  // The witness is the signed-in staff member, never typed by hand.
  const witness = useCurrentStaff().name
  const [consent, setConsent] = useState<Consent | null>(null)
  const [draft, setDraft] = useState<ProcedureDraft | null>(null)
  const [asa, setAsa] = useState<ProcedureDetails['asaClass'] | ''>('')
  const [sedation, setSedation] = useState<ProcedureDetails['sedation'] | ''>('')
  const [medicines, setMedicines] = useState<MedicineGiven[]>([{ name: '', doseText: '' }])
  const [sections, setSections] = useState<Record<string, string>>({})
  const [signedAt, setSignedAt] = useState<string | null>(null)
  const [problem, setProblem] = useState<ProcedureProblem | null>(null)
  const [busy, setBusy] = useState(false)
  // One key per action; a retry of the same action reuses it.
  const keys = useRef({ consent: crypto.randomUUID(), start: crypto.randomUUID() })

  const procedureOk = procedure.trim().length >= 3
  const signatureOk = signature !== null && (!typedName || agreed)

  const patientSigned = async () => {
    if (!signature || !signatureOk || !procedureOk || busy) return
    setBusy(true)
    setProblem(null)
    let c = consent
    if (!c) {
      const at = new Date().toISOString()
      const form = await data.render(procedure, signature, formatClinicDateTime(at), { witness, typedName })
      const out = await data.consent(patientId, form, at, keys.current.consent)
      if (out.kind === 'problem') {
        setBusy(false)
        return setProblem(out.problem)
      }
      c = out.value
      setConsent(c)
    }
    const started = await data.start(encounterId, keys.current.start)
    setBusy(false)
    if (started.kind === 'problem') return setProblem(started.problem)
    setDraft(started.value)
  }

  const missing = draft?.sections.filter((s) => s.required && !(sections[s.id] ?? '').trim()) ?? []
  const signNow = async () => {
    if (!draft || !consent || busy || missing.length) return
    setBusy(true)
    setProblem(null)
    const out = await data.sign(draft, detailsBody({ ...(asa ? { asaClass: asa } : {}), ...(sedation ? { sedation } : {}), medicines, consentId: consent.id }), sections)
    setBusy(false)
    if (out.kind === 'problem') {
      if (out.etag) setDraft({ ...draft, etag: out.etag })
      return setProblem(out.problem)
    }
    setSignedAt(new Date().toISOString())
  }

  const alert = problem && (
    <p role="alert" className="text-[13px] text-sh-text">
      {procedureProblemText(problem)}
    </p>
  )

  if (signedAt)
    return (
      <Card titleSize="sm" title="Procedure note">
        <p role="status" className="flex items-center gap-[8px] text-[14px] text-sh-text">
          <Icon icon={CheckCircle2} size={16} className="text-sh-norm" />
          Procedure note signed {formatClinicDateTime(signedAt)}. The signed consent is on the patient's record.
        </p>
      </Card>
    )

  if (!added) {
    if (!canAdd) return null
    return (
      <div>
        <Pill variant="control" size="xl" icon={Plus} onClick={() => setAdded(true)}>
          Add a procedure note
        </Pill>
      </div>
    )
  }

  if (!draft)
    return (
      <Card titleSize="sm" title="Procedure note">
        <div className="flex flex-col gap-[12px]">
          <p className="text-[13px] text-sh-text-2">First the patient signs the consent. The note starts once it is signed.</p>
          <VoiceField id="procedure-name" label="Procedure" mic="flag" singleLine value={procedure} onChange={(v) => setProcedure(v)} maxLength={200} placeholder="For example: lumbar puncture" disabled={busy || consent !== null} />
          {procedureOk && <p className="rounded-[14px] bg-sh-inner p-[12px] text-[14px]/[1.5] text-sh-text">{consentStatement(procedure)}</p>}
          <SignaturePad
            label="Patient's signature"
            onChange={(c, typed) => {
              setSignature(c)
              setTypedName(typed)
              if (!typed) setAgreed(false)
            }}
            disabled={busy || consent !== null}
          />
          {typedName && signature && (
            <label className="flex min-h-[44px] items-center gap-[10px] text-[14px] text-sh-text">
              <input type="checkbox" className="size-[20px]" checked={agreed} disabled={busy || consent !== null} onChange={(e) => setAgreed(e.target.checked)} />
              I agree to this procedure
            </label>
          )}
          <p className="text-[13px] text-sh-text-2">Witness: {witness}</p>
          {consent && (
            <p role="status" className="text-[13px] text-sh-text-2">
              Consent signed {formatClinicDateTime(consent.signedAt)}.
            </p>
          )}
          {alert}
          <div className="flex justify-end">
            <Pill variant="primary" size="xl" icon={ClipboardSignature} disabled={busy || !procedureOk || (!signatureOk && !consent)} onClick={() => void patientSigned()}>
              {busy ? 'Saving…' : consent ? 'Start the note' : 'Patient signed'}
            </Pill>
          </div>
        </div>
      </Card>
    )

  return (
    <Card titleSize="sm" title={`Procedure note · ${procedure.trim()}`}>
      <div className="flex flex-col gap-[12px]">
        {consent && <p className="text-[13px] text-sh-text-2">Consent signed {formatClinicDateTime(consent.signedAt)}.</p>}
        <div className="grid grid-cols-1 gap-[12px] sm:grid-cols-2">
          <label className={label}>
            ASA class
            <Select value={asa} onChange={(e) => setAsa(e.target.value as ProcedureDetails['asaClass'] | '')}>
              <option value="">Not recorded</option>
              {ASA_CLASSES.map((a) => (
                <option key={a} value={a}>
                  ASA {a}
                </option>
              ))}
            </Select>
          </label>
          <label className={label}>
            Sedation
            <Select value={sedation} onChange={(e) => setSedation(e.target.value as ProcedureDetails['sedation'] | '')}>
              <option value="">Not recorded</option>
              {Object.entries(SEDATION_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          </label>
        </div>
        <fieldset className="flex flex-col gap-[8px]">
          <legend className="mb-[4px] text-[13px] font-semibold text-sh-text-2">Medicines given</legend>
          {medicines.map((m, i) => (
            <div key={i} className="flex flex-wrap items-center gap-[8px]">
              <TextInput
                className="min-w-0 flex-1 basis-[180px]"
                aria-label={`Medicine ${i + 1}`}
                placeholder="Medicine"
                value={m.name}
                maxLength={200}
                onChange={(e) => setMedicines((list) => list.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))}
              />
              <TextInput
                className="min-w-0 flex-1 basis-[180px]"
                aria-label={`Dose and route of medicine ${i + 1}`}
                placeholder="Dose and route, for example 5 mL 1% lidocaine SC"
                value={m.doseText}
                maxLength={200}
                onChange={(e) => setMedicines((list) => list.map((x, j) => (j === i ? { ...x, doseText: e.target.value } : x)))}
              />
              {medicines.length > 1 && (
                <Pill variant="control" size="xl" icon={Trash2} aria-label={`Remove medicine ${i + 1}`} onClick={() => setMedicines((list) => list.filter((_, j) => j !== i))} />
              )}
            </div>
          ))}
          <div>
            <Pill variant="control" size="xl" icon={Plus} onClick={() => setMedicines((list) => [...list, { name: '', doseText: '' }])}>
              Add a medicine
            </Pill>
          </div>
        </fieldset>
        {draft.sections.map((s) => (
          <VoiceField
            key={s.id}
            id={`procedure-section-${s.id}`}
            label={s.required ? s.title : `${s.title} (optional)`}
            mic="flag"
            rows={3}
            value={sections[s.id] ?? ''}
            onChange={(v) => setSections((x) => ({ ...x, [s.id]: v }))}
            {...(s.required ? { required: true } : {})}
          />
        ))}
        {draft.sections.length === 0 && <p className="text-[13px] text-sh-text-2">Write what was done in the visit note.</p>}
        {missing.length > 0 && <p className="text-[12px] text-sh-text-2">Still to write: {missing.map((s) => s.title).join(', ')}.</p>}
        {alert}
        <div className="flex justify-end">
          <Pill variant="primary" size="xl" icon={CheckCircle2} disabled={busy || missing.length > 0} onClick={() => void signNow()}>
            {busy ? 'Signing…' : 'Sign procedure note'}
          </Pill>
        </div>
      </div>
    </Card>
  )
}
