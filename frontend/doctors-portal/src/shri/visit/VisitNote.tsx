/**
 * W17 (#635), wiring B2b: the visit's note in the Note tab. The note editor from the consultation
 * screen (NoteEditor, B1) with the same rules, autosave and sign, laid out in the tab instead of
 * its own screen frame. Typed text is never lost on the way out (Vimal, #635, 7738707728): leaving
 * this visit saves what was typed, and closing or reloading the page with unsaved text asks first.
 */

import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'

import { INSTRUCTIONS_SEED, noteSeedsFor, type Encounter } from '@/data/clinical'
import type { Patient } from '@/data/kit'

import { useClinical } from '../../../shri-health/clinical'
import { NoteEditor } from '../notes/NoteAuthoring'

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

/** Whether this visit's note has typed text the server doesn't have yet. */
export function hasUnsavedNote(encounterId: string): boolean {
  const { notes, server } = useClinical.getState()
  const text = notes[encounterId]?.text ?? {}
  const saved = server[encounterId]?.saved ?? {}
  return Object.entries(text).some(([key, value]) => (saved[key] ?? '') !== value)
}

/**
 * `onePage`: the note inside the one-page consultation (#635 Stage 2), whose user signs with the
 * bar's Sign & finish. The diagnoses card and that button are the only ones, so the editor's own
 * ICD-10 card, Draft badge and Save draft / Sign bar are left out while the note is a draft.
 */
export function VisitNote({ encounter, patient, onePage }: { encounter: Encounter; patient: Patient; onePage?: boolean }) {
  const navigate = useNavigate()
  const saveDraft = useClinical((s) => s.saveDraft)
  const draftOnPage = useClinical((s) => Boolean(onePage) && (s.notes[encounter.id]?.status ?? 'draft') === 'draft')
  // As the consultation screen: the patient instructions are a section with the API only.
  const seeds = REAL_API ? [...noteSeedsFor(patient.id), INSTRUCTIONS_SEED] : noteSeedsFor(patient.id)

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
      onSigned={() => navigate('/')}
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
