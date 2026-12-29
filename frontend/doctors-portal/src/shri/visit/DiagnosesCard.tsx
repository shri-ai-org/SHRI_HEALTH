/**
 * The consultation page's diagnoses card (#635 Stage 2): the visit's diagnoses as chips, ICD-10
 * search to add one, and removal with a reason, which marks it entered-in-error (D24; nothing is
 * deleted). Reuses the clinical store and the ICD-10 picker the Problems screen uses. AI
 * suggestions to accept or reject come with Draft with AI (listAmbientSuggestions).
 */
import { Stethoscope, X } from 'lucide-react'
import { Component, Suspense, useState, type ReactNode } from 'react'

import { useCurrentStaff } from '@/store/session'
import { cardId } from '../../../shri-health/beforeSigning'
import { useClinical } from '../../../shri-health/clinical'
import { useProblemsFor } from '../../../shri-health/record'
import { forget } from '../../../shri-health/resource'
import { TextInput } from '../ui/forms'
import { IcdPicker } from '../ui/IcdPicker'
import { VoiceField } from '../ui/VoiceField'
import { Icon, Pill } from '../ui/primitives'
import { SECTION } from './sections'

function Diagnoses({ encounterId, readOnly }: { encounterId: string; readOnly: boolean }) {
  const problems = useProblemsFor(encounterId)
  const addProblem = useClinical((s) => s.addProblem)
  const removeProblem = useClinical((s) => s.removeProblem)
  const me = useCurrentStaff()
  const [notice, setNotice] = useState('')
  const [removing, setRemoving] = useState<{ id: string; label: string; reason: string; tried: boolean } | null>(null)
  const [busy, setBusy] = useState(false)

  function add(d: { label: string; icd10: string }) {
    setNotice('')
    if (problems.some((p) => p.icd10 === d.icd10) || !addProblem(encounterId, d, me.name, new Date().toISOString())) setNotice(`${d.label} is already on the list.`)
  }
  async function remove() {
    if (!removing) return
    if (removing.reason.trim().length < 3) return setRemoving({ ...removing, tried: true })
    setBusy(true)
    const done = await removeProblem(encounterId, removing.id, removing.label, removing.reason.trim())
    setBusy(false)
    if (done) setRemoving(null)
    else setNotice('The diagnosis could not be removed. Try again.')
  }

  return (
    <>
      {problems.length === 0 ? (
        <p className="text-[13px] text-sh-text-2">{readOnly ? 'No diagnosis was recorded for this visit.' : 'No diagnosis yet. Search ICD-10 to add one.'}</p>
      ) : (
        <ul aria-label="Diagnoses" className="flex flex-wrap gap-[6px]">
          {problems.map((p) => (
            <li key={p.id} className={`inline-flex items-center gap-[4px] bg-sh-inner pl-[10px] text-[13px] ${readOnly ? 'min-h-[32px] rounded-[16px] py-[6px] pr-[10px]' : 'rounded-full py-[2px] pr-[2px]'}`}>
              <span className="font-medium tabular-nums">{p.icd10}</span>
              <span>{p.label}</span>
              {!readOnly && <button type="button" aria-label={`Remove ${p.label}`} className="grid size-[28px] place-items-center rounded-full text-sh-text-2 hover:bg-sh-hover max-[1023px]:size-[44px]" onClick={() => setRemoving({ id: p.id, label: p.label, reason: '', tried: false })}>
                <Icon icon={X} size={14} />
              </button>}
            </li>
          ))}
        </ul>
      )}
      {!readOnly && removing && (
        <div className="mt-[10px] flex flex-wrap items-end gap-[8px] rounded-[14px] bg-sh-inner p-[10px]">
          <span className="flex min-w-[220px] flex-1 flex-col gap-[4px] text-[13px]">
            {/* D126: every free-text field has the dictation mic, as the Problems screen's reason does. */}
            <label htmlFor={`${encounterId}-dx-remove-${removing.id}`}>Why remove {removing.label}?</label>
            <VoiceField
              id={`${encounterId}-dx-remove-${removing.id}`}
              label={`Why remove ${removing.label}?`}
              mic="flag"
              value={removing.reason}
              onChange={(reason) => setRemoving({ ...removing, reason, tried: false })}
              box={
                <TextInput
                  id={`${encounterId}-dx-remove-${removing.id}`}
                  value={removing.reason}
                  maxLength={500}
                  autoFocus
                  placeholder="Coded in error, say"
                  aria-invalid={removing.tried || undefined}
                  onChange={(e) => setRemoving({ ...removing, reason: e.target.value, tried: false })}
                />
              }
            />
            {removing.tried && <span role="alert" className="text-[12px] text-sh-crit-fg">Give a reason of at least 3 characters.</span>}
          </span>
          <Pill variant="control" size="md" className="max-[1023px]:min-h-[44px]" onClick={() => setRemoving(null)}>Cancel</Pill>
          <Pill variant="primary" size="md" className="max-[1023px]:min-h-[44px]" disabled={busy} onClick={() => void remove()}>Remove</Pill>
        </div>
      )}
      {!readOnly && <div className="mt-[10px]">
        <IcdPicker id={`${encounterId}-dx-search`} onPick={(o) => add({ label: o.label, icd10: o.code })} selected={problems.map((p) => p.icd10)} className="max-w-[440px]" />
      </div>}
      {notice && <p role="status" className="mt-[8px] text-[13px] text-sh-text-2">{notice}</p>}
    </>
  )
}

/** `readOnly` once the visit is signed (done): the list only, no remove or ICD-10 search (Vimal's audit, 8017699378). */
export function DiagnosesCard({ encounterId, readOnly = false }: { encounterId: string; readOnly?: boolean }) {
  return (
    <section id={cardId('diagnoses')} tabIndex={-1} aria-labelledby="diagnoses-title" className={`h-full rounded-[20px] bg-sh-card p-[16px] text-sh-text ${SECTION}`}>
      <div className="mb-[10px] flex items-center gap-[10px]">
        <span className="grid size-[30px] place-items-center rounded-[10px] bg-sh-accent-soft text-sh-accent-ink"><Icon icon={Stethoscope} size={16} /></span>
        <h2 id="diagnoses-title" className="text-[14px] font-semibold">Diagnoses</h2>
      </div>
      <ReadFailed encounterId={encounterId}>
        <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading the diagnoses…</p>}>
          <Diagnoses encounterId={encounterId} readOnly={readOnly} />
        </Suspense>
      </ReadFailed>
    </section>
  )
}

/** A failed read says so in the card, with Try again, instead of taking down the page. */
class ReadFailed extends Component<{ encounterId: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <p role="alert" className="text-[13px] text-sh-warn-fg">
        The diagnoses could not be loaded.{' '}
        <button type="button" className="font-semibold underline max-[1023px]:min-h-[44px]" onClick={() => { forget(`diagnoses:${this.props.encounterId}`); this.setState({ failed: false }) }}>
          Try again
        </button>
      </p>
    )
  }
}
