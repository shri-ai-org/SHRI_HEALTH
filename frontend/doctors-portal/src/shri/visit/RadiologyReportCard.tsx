/**
 * W13 (#635, AI radiology report), behind VITE_FEATURE_RADIOLOGY_REPORT: before the visit's note
 * exists, the clinician dictates the read and AI-01 drafts it into the practice's "Radiology report"
 * template (createNoteDraft with RADIOLOGY: Exam, Reason for study, Comparison, Findings,
 * Impression; Vimal, #85 7941463254). The draft follows the stricter rules on the server: only
 * dictated findings, numbers and sides as said, an impression that adds nothing. It is then an
 * ordinary note: edited, decided per AI section and signed in the note editor below (D70).
 */
import { ScanLine, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { ApiError } from '../../../../src/api/client'
import { AiFeatureDown } from '../../../shri-health/aiStatus'
import { useClinical } from '../../../shri-health/clinical'
import { RADIOLOGY_TEMPLATE_CODE } from '../../../shri-health/noteTemplates'
import { Card, Icon, Pill } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'

export function radiologyProblem(e: unknown): string {
  if (e instanceof AiFeatureDown) return e.message
  if (e instanceof ApiError && e.status === 403) return 'Not available for your role.'
  return "The report couldn't be drafted. Your dictation is still here; try again."
}

export function RadiologyReportCard({ encounterId }: { encounterId: string }) {
  const draftWithAi = useClinical((s) => s.draftWithAi)
  const [dictation, setDictation] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const draft = async () => {
    setBusy(true)
    setProblem(null)
    try {
      await draftWithAi(encounterId, dictation.trim(), { templateCode: RADIOLOGY_TEMPLATE_CODE })
    } catch (e) {
      setProblem(radiologyProblem(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card titleSize="sm" title="Radiology report">
      <div className="flex flex-col gap-[12px]">
        <p className="flex items-start gap-[8px] text-[13px] text-sh-text-2">
          <Icon icon={ScanLine} size={16} className="mt-[1px] shrink-0 text-sh-text-2" />
          Dictate the exam, reason, comparison, findings and impression. AI drafts the report from your words only; you review each section and sign below.
        </p>
        <VoiceField id={`${encounterId}-radiology-dictation`} label="Your read" placeholder="Type your read, or press the microphone…" typedPlaceholder="Type your read…" required value={dictation} onChange={(v) => setDictation(v)} maxLength={20000} disabled={busy} />
        {problem && (
          <p role="alert" className="text-[13px] text-sh-text">
            {problem}
          </p>
        )}
        {busy && (
          <p role="status" className="text-[13px] text-sh-text-2">
            Drafting the report…
          </p>
        )}
        <div className="flex justify-end">
          <Pill variant="primary" size="xl" icon={Sparkles} disabled={busy || dictation.trim().length < 10} onClick={() => void draft()}>
            {busy ? 'Drafting…' : 'Draft report'}
          </Pill>
        </div>
      </div>
    </Card>
  )
}
