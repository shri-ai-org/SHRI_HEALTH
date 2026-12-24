/**
 * W14 (#635, the smart H&P), behind VITE_FEATURE_SMART_HP: before the visit's note exists, the
 * clinician picks its template. For the New patient visit and Annual physical templates, "Fill from
 * the chart" (on by default) starts the history sections from the chart (createNote
 * `prefillFromChart`; fixed rules on the server, never AI). Typing straight into the note instead
 * starts it as SOAP, as before.
 */
import { FileText } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { NoteTemplate } from '../../../../src/api/generated/model'
import { ApiError } from '../../../../src/api/client'
import { useClinical } from '../../../shri-health/clinical'
import { loadNoteTemplates, NON_VISIT_TEMPLATE_CODES, offersPrefill } from '../../../shri-health/noteTemplates'
import { PROCEDURE_TEMPLATE_CODE } from '../../../shri-health/procedureNote'
import { Card, Pill } from '../ui/primitives'

type Load = { state: 'loading' } | { state: 'error' } | { state: 'ready'; templates: NoteTemplate[] }

export function NoteTemplatePicker({ encounterId }: { encounterId: string }) {
  const startNote = useClinical((s) => s.startNote)
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [chosen, setChosen] = useState<string | null>(null)
  const [fromChart, setFromChart] = useState(true)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    setLoad({ state: 'loading' })
    loadNoteTemplates().then(
      (all) => {
        if (!live) return
        // The procedure note has its own card (W9).
        const templates = all.filter((t) => t.code !== PROCEDURE_TEMPLATE_CODE && !NON_VISIT_TEMPLATE_CODES.includes(t.code))
        setLoad({ state: 'ready', templates })
        setChosen((c) => c ?? (templates.find((t) => t.code === 'SOAP') ?? templates[0])?.id ?? null)
      },
      // Without the templates (or the permission to read them) the note still starts as SOAP when typed in.
      (e: unknown) => live && setLoad(e instanceof ApiError && e.status === 403 ? { state: 'ready', templates: [] } : { state: 'error' }),
    )
    return () => {
      live = false
    }
  }, [attempt])

  if (load.state === 'loading')
    return (
      <Card titleSize="sm" title="Start the note">
        <p role="status" className="text-[13px] text-sh-text-2">Loading the practice's note templates…</p>
      </Card>
    )

  if (load.state === 'error')
    return (
      <Card titleSize="sm" title="Start the note">
        <div className="flex flex-wrap items-center gap-[12px]">
          <p role="alert" className="text-[13px] text-sh-text">The note templates couldn't be loaded. You can still type the note below.</p>
          <Pill variant="control" size="lg" className="min-h-[44px]" onClick={() => setAttempt((a) => a + 1)}>
            Retry
          </Pill>
        </div>
      </Card>
    )

  if (load.templates.length < 2) return null

  const template = load.templates.find((t) => t.id === chosen)
  const prefill = !!template && offersPrefill(template.code)

  const start = async () => {
    if (!template) return
    setBusy(true)
    setFailed(null)
    try {
      await startNote(encounterId, template.id, prefill && fromChart)
    } catch {
      setFailed("The note couldn't be started. Try again.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card titleSize="sm" title="Start the note">
      <div className="flex flex-col gap-[12px]">
        <fieldset className="flex flex-col gap-[8px]">
          <legend className="mb-[6px] text-[13px] text-sh-text-2">Pick a template, or type below to start a SOAP note.</legend>
          <div className="grid grid-cols-1 gap-[8px] sm:grid-cols-2">
            {load.templates.map((t) => (
              <label
                key={t.id}
                className="flex min-h-[44px] cursor-pointer items-center gap-[10px] rounded-[12px] bg-sh-inner px-[12px] py-[8px] text-[14px] text-sh-text has-[:checked]:ring-2 has-[:checked]:ring-sh-accent"
              >
                <input
                  type="radio"
                  name={`${encounterId}-note-template`}
                  value={t.id}
                  checked={chosen === t.id}
                  onChange={() => {
                    setChosen(t.id)
                    setFromChart(true)
                  }}
                  disabled={busy}
                  className="h-[18px] w-[18px]"
                />
                {t.name}
              </label>
            ))}
          </div>
        </fieldset>
        {prefill && (
          <label className="flex min-h-[44px] cursor-pointer items-start gap-[10px] py-[8px] text-[14px] text-sh-text">
            <input type="checkbox" checked={fromChart} onChange={(e) => setFromChart(e.target.checked)} disabled={busy} className="mt-[2px] h-[18px] w-[18px]" aria-describedby={`${encounterId}-from-chart-hint`} />
            <span>
              Fill from the chart
              <span id={`${encounterId}-from-chart-hint`} className="block text-[13px] text-sh-text-2">
                Past medical, family and social history, medications and allergies start from the chart. You can edit them.
              </span>
            </span>
          </label>
        )}
        {failed && (
          <p role="alert" className="text-[13px] text-sh-text">
            {failed}
          </p>
        )}
        <div className="flex justify-end">
          <Pill variant="primary" size="xl" icon={FileText} disabled={busy || !template} onClick={() => void start()}>
            {busy ? 'Starting…' : 'Start note'}
          </Pill>
        </div>
      </div>
    </Card>
  )
}
