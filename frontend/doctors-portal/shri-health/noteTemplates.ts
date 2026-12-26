/**
 * W14 (#635, the smart H&P), behind VITE_FEATURE_SMART_HP: the visit note starts from a template the
 * clinician picks, and the New patient visit and Annual physical templates can start their history
 * sections from the chart (createNote `prefillFromChart`, fixed rules on the server, never AI). The
 * screen keys each template section by its LOINC code; a section the server filled from the chart
 * comes back `entrySource: imported` and shows a "from the chart" tag (Vimal, #85 7948199860).
 */
import { listNoteTemplates } from '../../src/api/generated/endpoints/practice-setup/practice-setup'
import type { NoteSection, NoteTemplate, NoteTemplateList } from '../../src/api/generated/model'

/** Off unless the build sets VITE_FEATURE_SMART_HP=on. */
export function smartHpOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_SMART_HP === 'on'
}

/** W13 (#635): off unless the build sets VITE_FEATURE_RADIOLOGY_REPORT=on. */
export function radiologyReportOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_RADIOLOGY_REPORT === 'on'
}

/** Notes laid out by a template other than SOAP: the smart H&P (W14) or the radiology report (W13). */
export function templateNotesOn(env: Record<string, unknown> = import.meta.env): boolean {
  return smartHpOn(env) || radiologyReportOn(env)
}

export const RADIOLOGY_TEMPLATE_CODE = 'RADIOLOGY'

/** The templates whose history sections can start from the chart (the seed's codes). */
export const PREFILL_TEMPLATE_CODES: readonly string[] = ['NEW-VISIT', 'ANNUAL']

export function offersPrefill(templateCode: string): boolean {
  return PREFILL_TEMPLATE_CODES.includes(templateCode)
}

/** Template sections beyond SOAP and the patient instructions, by LOINC code. */
export const TEMPLATE_KEY_BY_CODE: Record<string, string> = {
  '10154-3': 'chiefComplaint',
  '10164-2': 'presentIllness',
  '11348-0': 'pastHistory',
  '10157-6': 'familyHistory',
  '29762-2': 'socialHistory',
  '10160-0': 'medications',
  '10155-0': 'allergies',
  '48765-2': 'allergies',
  '10187-3': 'reviewOfSystems',
  '29545-1': 'physicalExam',
  '51847-2': 'assessmentPlan',
  '11369-6': 'immunizations',
  // W13: the Radiology report template (RADIOLOGY, note type 18748-4).
  '55111-9': 'exam',
  '18785-6': 'studyReason',
  '18834-2': 'comparison',
  '18782-3': 'findings',
  '19005-8': 'impression',
}

/** Templates a visit note never starts from: they have their own screens (W9, W13). */
export const NON_VISIT_TEMPLATE_CODES: readonly string[] = ['PROCEDURE', 'RADIOLOGY']

/** A section's key; a code we don't know still shows, under the server's title, so nothing is signed unseen. */
export function sectionKey(code: string, keyByCode: Record<string, string>): string {
  return keyByCode[code] ?? `section:${code}`
}

/** One section of the note as the server has it, in the template's order. */
export interface NoteLayoutSection {
  key: string
  title: string
  required: boolean
  /** Filled from the chart by prefillFromChart. */
  fromChart: boolean
}

export function layoutFrom(sections: NoteSection[], keyByCode: Record<string, string>): NoteLayoutSection[] {
  const out: NoteLayoutSection[] = []
  for (const s of sections) {
    const key = sectionKey(s.code, keyByCode)
    if (!out.some((o) => o.key === key)) out.push({ key, title: s.title, required: s.required, fromChart: s.entrySource === 'imported' })
  }
  return out
}

/** Whether the note is laid out by a template other than SOAP (it has a section SOAP doesn't). */
export function isTemplateLayout(layout: NoteLayoutSection[] | undefined): boolean {
  return !!layout && layout.some((s) => Object.values(TEMPLATE_KEY_BY_CODE).includes(s.key) || s.key.startsWith('section:'))
}

/** The practice's active note templates a visit note can start from. */
export async function loadNoteTemplates(): Promise<NoteTemplate[]> {
  const list = (await listNoteTemplates({ limit: 100 })).data as NoteTemplateList
  return list.items.filter((t) => t.active)
}
