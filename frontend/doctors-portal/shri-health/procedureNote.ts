/**
 * Procedure note and consent (#635 W9), behind VITE_FEATURE_PROCEDURE_NOTE, built on the defaults
 * of NEEDS ANSWER 7941112993: the patient signs the consent on screen; the signed form (procedure,
 * consent statement, signature, Pacific date and time) is uploaded as a `document` file and recorded
 * as a `procedure` consent signed electronically. The procedure note starts from the practice's
 * PROCEDURE template when there is one, otherwise as a note of type LOINC 28570-0; its structured
 * part (ASA class, sedation, medicines given with typed doses, the consent) is saved with If-Match,
 * then the note is signed. Generated client only; nothing is logged.
 */
import { ApiError, etagOf } from '../../src/api/client'
import { createNote, signNote, updateNoteDraft } from '../../src/api/generated/endpoints/encounters/encounters'
import { completeUpload, createUploadUrl } from '../../src/api/generated/endpoints/files/files'
import { recordConsent } from '../../src/api/generated/endpoints/patients/patients'
import { listNoteTemplates } from '../../src/api/generated/endpoints/practice-setup/practice-setup'
import type { Consent, Note, NoteTemplateList, ProcedureDetails, UploadTicket } from '../../src/api/generated/model'

/** Off unless the build sets VITE_FEATURE_PROCEDURE_NOTE=on. */
export function procedureNoteOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_PROCEDURE_NOTE === 'on'
}

export const PROCEDURE_TEMPLATE_CODE = 'PROCEDURE'
export const PROCEDURE_NOTE_TYPE = { codings: [{ system: 'http://loinc.org', code: '28570-0', display: 'Procedure note' }] }

export const ASA_CLASSES = ['I', 'II', 'III', 'IV', 'V', 'VI', 'IE', 'IIE', 'IIIE', 'IVE', 'VE'] as const
export const SEDATION_LABELS: Record<NonNullable<ProcedureDetails['sedation']>, string> = {
  none: 'None',
  minimal: 'Minimal',
  moderate: 'Moderate',
  deep: 'Deep',
  general: 'General anesthesia',
}

/** The words the patient signs. */
export function consentStatement(procedure: string): string {
  return `I agree to ${procedure.trim()}. The reason for it, its risks, its benefits and the other choices were explained to me, and my questions were answered.`
}

export type ProcedureProblem = 'forbidden' | 'restricted' | 'locked' | 'stale' | 'visit-closed' | 'not-ready' | 'invalid' | 'offline' | 'session-expired' | 'error'

export function procedureProblem(err: unknown): ProcedureProblem {
  if (!(err instanceof ApiError)) return 'error'
  if (err.networkError) return 'offline'
  if (err.status === 401) return 'session-expired'
  if (err.status === 403) return err.code === 'break-glass-required' ? 'restricted' : 'forbidden'
  if (err.status === 409) return err.code === 'record-locked' ? 'locked' : 'visit-closed'
  if (err.status === 412 || err.status === 428) return 'stale'
  if (err.status === 422) return err.code === 'file-not-ready' ? 'not-ready' : 'invalid'
  return 'error'
}

export function procedureProblemText(p: ProcedureProblem): string {
  switch (p) {
    case 'forbidden':
      return "Your role can't write procedure notes."
    case 'restricted':
      return "Restricted chart: open the patient's chart with break-glass access first."
    case 'locked':
      return 'This procedure note is already signed.'
    case 'stale':
      return 'The note changed in another tab. Reload the visit, then try again.'
    case 'visit-closed':
      return "This visit isn't open, so a procedure note can't be added."
    case 'not-ready':
      return 'The signed form is still being checked. Try again in a minute.'
    case 'invalid':
      return 'Some details are missing or not valid. Check them and try again.'
    case 'offline':
      return "Couldn't reach the server. Check your connection and try again."
    case 'session-expired':
      return 'Your session ended. Sign in again to continue.'
    case 'error':
      return 'Something went wrong. Try again.'
  }
}

export type Outcome<T> = { kind: 'done'; value: T } | { kind: 'problem'; problem: ProcedureProblem }

const pause = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))
/** Waits while the uploaded form is scanned before the consent may point at it: about 20 seconds. */
export const SCAN_WAITS_MS = [1000, 2000, 3000, 5000, 8000]

async function sha256Hex(blob: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')
}

/**
 * Uploads the signed form (API_STANDARDS §15, purpose `document`), then records the consent; while the
 * file is scanned the server answers `422 file-not-ready`, so the same request is sent again after
 * each wait. The upload link is a bearer secret: used once, never kept or logged.
 */
export async function signConsent(
  patientId: string,
  form: Blob,
  signedAt: string,
  idempotencyKey: string,
  waits: number[] = SCAN_WAITS_MS,
): Promise<Outcome<Consent>> {
  try {
    const res0 = await createUploadUrl({ purpose: 'document', contentType: form.type, sizeBytes: form.size, sha256: await sha256Hex(form) })
    if (res0.status !== 201) return { kind: 'problem', problem: 'error' }
    const ticket = { data: res0.data as UploadTicket }
    const put = await fetch(ticket.data.uploadUrl, { method: 'PUT', headers: ticket.data.uploadHeaders ?? { 'Content-Type': form.type }, body: form, credentials: 'omit' }).catch(() => null)
    if (!put?.ok) return { kind: 'problem', problem: 'offline' }
    await completeUpload(ticket.data.fileId)
    for (let attempt = 0; ; attempt++) {
      try {
        const res = await recordConsent(
          patientId,
          { kind: 'procedure', decision: 'permit', signatureMethod: 'electronic', signedAt, signedFormFileId: ticket.data.fileId },
          { 'Idempotency-Key': idempotencyKey },
        )
        return { kind: 'done', value: res.data as Consent }
      } catch (err) {
        const wait = waits[attempt]
        if (err instanceof ApiError && err.code === 'file-not-ready' && wait !== undefined) {
          await pause(wait)
          continue
        }
        throw err
      }
    }
  } catch (err) {
    return { kind: 'problem', problem: procedureProblem(err) }
  }
}

export interface DraftSection {
  id: string
  title: string
  required: boolean
}
export interface ProcedureDraft {
  noteId: string
  etag: string
  sections: DraftSection[]
}

/** Starts the note: the PROCEDURE template's sections when the practice has one, else the bare note type. */
export async function startProcedureNote(encounterId: string, idempotencyKey: string): Promise<Outcome<ProcedureDraft>> {
  try {
    const templates = (await listNoteTemplates({ limit: 100 })).data as NoteTemplateList
    const tpl = templates.items.find((t) => t.code === PROCEDURE_TEMPLATE_CODE)
    const res = await createNote(encounterId, tpl ? { templateId: tpl.id } : { noteType: PROCEDURE_NOTE_TYPE, title: 'Procedure note' }, { 'Idempotency-Key': idempotencyKey })
    const etag = etagOf(res)
    if (!etag) return { kind: 'problem', problem: 'error' }
    const note = res.data as Note
    return {
      kind: 'done',
      value: { noteId: note.id, etag, sections: [...note.sections].sort((a, b) => a.sequence - b.sequence).map((s) => ({ id: s.id, title: s.title, required: s.required })) },
    }
  } catch (err) {
    return { kind: 'problem', problem: procedureProblem(err) }
  }
}

export interface MedicineGiven {
  name: string
  doseText: string
}

/** The structured part as sent: empty medicine rows left out, empty doses never sent as "". */
export function detailsBody(d: { asaClass?: ProcedureDetails['asaClass']; sedation?: ProcedureDetails['sedation']; medicines: MedicineGiven[]; consentId: string }): ProcedureDetails {
  const medicationsGiven = d.medicines
    .filter((m) => m.name.trim())
    .map((m) => ({ name: m.name.trim(), ...(m.doseText.trim() ? { doseText: m.doseText.trim() } : {}) }))
  return {
    ...(d.asaClass ? { asaClass: d.asaClass } : {}),
    ...(d.sedation ? { sedation: d.sedation } : {}),
    ...(medicationsGiven.length ? { medicationsGiven } : {}),
    consentId: d.consentId,
  }
}

/** Saves the details and the section text at the version read, then signs that version. Returns the newest ETag on failure. */
export async function saveAndSign(
  draft: ProcedureDraft,
  details: ProcedureDetails,
  sections: Record<string, string>,
): Promise<Outcome<null> & { etag?: string }> {
  let etag = draft.etag
  try {
    const text = Object.entries(sections).map(([id, t]) => ({ id, text: t.trim() }))
    const saved = await updateNoteDraft(draft.noteId, { procedureDetails: details, ...(text.length ? { sections: text } : {}) }, { 'If-Match': etag })
    etag = etagOf(saved) ?? etag
    await signNote(draft.noteId, { 'If-Match': etag })
    return { kind: 'done', value: null }
  } catch (err) {
    return { kind: 'problem', problem: procedureProblem(err), etag }
  }
}

/** How the consent was signed: the witnessing staff member (the signed-in user) and whether the patient typed their name. */
export interface SignedHow {
  witness: string
  typedName: boolean
}

/** The form the patient signed, as a PNG: procedure, statement, signature, witness, how and when it was signed (Pacific). */
export async function renderSignedForm(procedure: string, signature: HTMLCanvasElement, signedAtLabel: string, how: SignedHow): Promise<Blob> {
  const c = document.createElement('canvas')
  c.width = 1200
  c.height = 760
  const g = c.getContext('2d')!
  g.fillStyle = '#ffffff'
  g.fillRect(0, 0, c.width, c.height)
  g.fillStyle = '#111827'
  g.font = '600 36px sans-serif'
  g.fillText('Consent for a procedure', 60, 90)
  g.font = '26px sans-serif'
  const words = consentStatement(procedure).split(' ')
  let line = ''
  let y = 160
  for (const w of words) {
    const next = line ? `${line} ${w}` : w
    if (g.measureText(next).width > 1080) {
      g.fillText(line, 60, y)
      y += 38
      line = w
    } else line = next
  }
  g.fillText(line, 60, y)
  g.drawImage(signature, 60, y + 40, 640, 240)
  g.fillStyle = '#374151'
  g.font = '22px sans-serif'
  g.fillText(`Witnessed by ${how.witness}`, 60, c.height - 96)
  g.fillText(`${how.typedName ? 'Signed by typed name' : 'Signed electronically'} on ${signedAtLabel} (Pacific time)`, 60, c.height - 60)
  return new Promise((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error('No image'))), 'image/png'))
}
