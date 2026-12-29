/**
 * W17 (#635), wiring B2b: the visit's note in the Note tab. The note editor from the consultation
 * screen (NoteEditor, B1) with the same rules, autosave and sign, laid out in the tab instead of
 * its own screen frame. Typed text is never lost on the way out (Vimal, #635, 7738707728): leaving
 * this visit saves what was typed, and closing or reloading the page with unsaved text asks first.
 */

import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'

import { INSTRUCTIONS_SEED, noteSeedsFor, type Encounter, type NoteKey, type NoteSectionSeed } from '@/data/clinical'
import type { Patient } from '@/data/kit'

import { useClinical } from '../../../shri-health/clinical'
import { isTemplateLayout, radiologyReportOn, smartHpOn, templateNotesOn, type NoteLayoutSection } from '../../../shri-health/noteTemplates'
import { NoteEditor } from '../notes/NoteAuthoring'
import { inLiveCall } from '../telehealth/liveCall'
import { NoteTemplatePicker } from './NoteTemplatePicker'
import { RadiologyReportCard } from './RadiologyReportCard'

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

/** Whether this visit's note has typed text the server doesn't have yet. */
export function hasUnsavedNote(encounterId: string): boolean {
  const { notes, server } = useClinical.getState()
  const text = notes[encounterId]?.text ?? {}
  const saved = server[encounterId]?.saved ?? {}
  return Object.entries(text).some(([key, value]) => (saved[key] ?? '') !== value)
}

/** W14: a template note's sections as the editor's seeds, in the template's order. */
export function templateSeeds(layout: NoteLayoutSection[]): NoteSectionSeed[] {
  return layout.map((l) => ({
    ...INSTRUCTIONS_SEED,
    key: l.key as NoteKey,
    label: l.title,
    optional: !l.required,
    tag: l.fromChart ? 'from the chart' : undefined,
  }))
}

/**
 * `onePage`: the note inside the one-page consultation (#635 Stage 2), whose user signs with the
 * bar's Sign & finish. The diagnoses card and that button are the only ones, so the editor's own
 * ICD-10 card, Draft badge and Save draft / Sign bar are left out while the note is a draft.
 */
export function VisitNote({ encounter, patient, onePage, locked }: { encounter: Encounter; patient: Patient; onePage?: boolean; locked?: boolean }) {
  const navigate = useNavigate()
  const saveDraft = useClinical((s) => s.saveDraft)
  const draftOnPage = useClinical((s) => Boolean(onePage) && (s.notes[encounter.id]?.status ?? 'draft') === 'draft')
  // As the consultation screen: the patient instructions are a section with the API only.
  const soapSeeds = REAL_API ? [...noteSeedsFor(patient.id), INSTRUCTIONS_SEED] : noteSeedsFor(patient.id)
  // W14 (smart H&P, off by default): before the note exists, pick its template; a template note shows its own sections.
  // W13 (radiology report, off by default): or draft the note as a radiology report from dictation.
  const server = useClinical((s) => s.server[encounter.id])
  const text = useClinical((s) => s.notes[encounter.id]?.text)
  const layout = REAL_API && templateNotesOn() ? server?.layout : undefined
  const seeds = layout && isTemplateLayout(layout) ? templateSeeds(layout) : soapSeeds
  const typed = Object.values(text ?? {}).some((t) => t.trim() !== '')
  const unstarted = REAL_API && !!server && !server.noteId && !typed
  const picker =
    unstarted && (smartHpOn() || radiologyReportOn()) ? (
      <>
        {smartHpOn() && <NoteTemplatePicker encounterId={encounter.id} />}
        {radiologyReportOn() && <RadiologyReportCard encounterId={encounter.id} />}
      </>
    ) : undefined

  // Leaving this visit (another visit, My Day, anywhere in the app) saves what was typed.
  useEffect(
    () => () => {
      if (hasUnsavedNote(encounter.id)) saveDraft(encounter.id, 'auto')
    },
    [encounter.id, saveDraft],
  )
  // Closing or reloading the browser tab can't wait for a save, so it asks first.
  useEffect(() => {
    const ask = (ev: BeforeUnloadEvent) => {
      if (!hasUnsavedNote(encounter.id)) return
      ev.preventDefault()
      ev.returnValue = ''
    }
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [encounter.id])

  return (
    <NoteEditor
      encounter={encounter}
      patient={patient}
      seeds={seeds}
      scribeModel="scribe v5.1.2"
      locked={locked}
      noteTop={picker}
      onSigned={() => { if (!inLiveCall()) navigate('/') }}
      showCoding={!onePage}
      frame={({ chips, actions, actionBar, body }) => (
        <section aria-label="Visit note" className="flex min-w-0 flex-col gap-[16px]">
          {!draftOnPage && (
            <div className="flex flex-wrap items-center gap-[8px]">
              {chips}
              <div className="ml-auto flex flex-wrap items-center gap-[8px]">{actions}</div>
            </div>
          )}
          {body}
          {!draftOnPage && (
            <div role="toolbar" aria-label="Note actions" className="flex flex-wrap items-center gap-[12px] rounded-[16px] bg-sh-inner px-[14px] py-[10px]">
              {actionBar}
            </div>
          )}
        </section>
      )}
    />
  )
}
