// SHRI_HEALTH: Administration > AI features (D125, D128): the clinic-wide AI switch and each
// feature's switch, per role where the answer carries roles (shri-health/admin/aiSettings.ts).
// Nothing is sent until Save; Save lists the changes first and needs a reason when anything is
// turned off. Read-only without ai-settings:update. Behind VITE_FEATURE_ADMIN_AI_SETTINGS.
import { Sparkles } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'

import { Alert } from '../../src/components/ui/Alert'
import { Button } from '../../src/components/ui/Button'
import { Card, CardBody, CardHeader } from '../../src/components/ui/Card'
import { DictationField, dictationEnabled } from '../../src/components/ui/DictationField'
import { Modal } from '../../src/components/ui/Modal'
import { TextAreaField } from '../../src/pages/register/fields'
import type { AiSettingsUpdate } from '../../../src/api/generated/model'
import { Toggle } from '../AiSettingsSwitch'
import { useAdminAccess } from './access'
import {
  REASON_MAX,
  ROLES,
  UPDATE_PERMISSION,
  changesBetween,
  featureName,
  loadAiSettings,
  needsReason,
  problemText,
  roleName,
  saveAiSettings,
  toDraft,
  updateBody,
  type Draft,
  type SettingsProblem,
  type SettingsRead,
} from './aiSettings'
import { when } from './format'

/** The two calls, passed in by tests; the app uses the real ones. */
export interface AiSettingsData {
  load: () => Promise<SettingsRead>
  save: (body: AiSettingsUpdate, etag: string) => Promise<SettingsRead>
}
const REAL: AiSettingsData = { load: loadAiSettings, save: saveAiSettings }

type Loaded = { was: Draft; etag: string }

export function AiSettingsPage({ data = REAL, mayChange }: { data?: AiSettingsData; mayChange?: boolean }) {
  const { permissions } = useAdminAccess()
  const canChange = mayChange ?? Boolean(permissions?.has(UPDATE_PERMISSION))
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [problem, setProblem] = useState<SettingsProblem | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)

  const load = useCallback(async () => {
    setProblem(null)
    setLoaded(null)
    const r = await data.load()
    if (r.kind === 'problem') return setProblem(r.problem)
    const d = toDraft(r.settings)
    setLoaded({ was: d, etag: r.etag })
    setDraft(d)
  }, [data])
  useEffect(() => {
    void load()
  }, [load])

  const changes = loaded && draft ? changesBetween(loaded.was, draft) : []
  const reasonNeeded = loaded && draft ? needsReason(loaded.was, draft) : false
  const reasonError = reasonNeeded && reason.trim() === '' ? 'Say why it is turned off.' : undefined

  const save = async () => {
    if (!loaded || !draft || busy || reasonError) return
    setBusy(true)
    const r = await data.save(updateBody(loaded.was, draft, reason), loaded.etag)
    setBusy(false)
    if (r.kind === 'problem') {
      setConfirming(false)
      return setProblem(r.problem)
    }
    const d = toDraft(r.settings)
    setLoaded({ was: d, etag: r.etag })
    setDraft(d)
    setConfirming(false)
    setReason('')
    setSaved(true)
  }

  const setFeature = (feature: string, patch: { enabled?: boolean; role?: [string, boolean] }) => {
    setSaved(false)
    setDraft((d) =>
      d && {
        ...d,
        features: d.features.map((f) => {
          if (f.feature !== feature) return f
          if (patch.enabled !== undefined) return { ...f, enabled: patch.enabled }
          const [role, on] = patch.role!
          const roles = new Set(f.roles ?? [])
          if (on) roles.add(role)
          else roles.delete(role)
          return { ...f, roles: ROLES.filter((r) => roles.has(r)) }
        }),
      },
    )
  }

  let body
  if (problem?.kind === 'forbidden') body = <Alert tone="warning" title={problemText(problem)} />
  else if (!loaded || !draft)
    body = problem ? (
      <div className="space-y-3">
        <Alert tone="critical" title={problemText(problem)} />
        <Button variant="outline" size="lg" onClick={() => void load()}>
          Try again
        </Button>
      </div>
    ) : (
      <p role="status" className="text-sm text-ink-muted">
        Loading the AI settings…
      </p>
    )
  else
    body = (
      <div className="space-y-4">
        {problem && (
          <div className="space-y-3">
            <Alert tone={problem.kind === 'stale' ? 'warning' : 'critical'} title={problemText(problem)} />
            {problem.kind === 'stale' && (
              <Button variant="outline" size="lg" onClick={() => void load()}>
                Reload
              </Button>
            )}
          </div>
        )}
        {saved && <Alert tone="stable" title="Saved. The changes apply from the next AI request." />}
        <div className="rounded-xl border border-border-soft">
          <Toggle label="AI features for the clinic" on={draft.clinicEnabled} disabled={!canChange} onChange={(on) => (setSaved(false), setDraft({ ...draft, clinicEnabled: on }))} />
        </div>
        <ul aria-label="AI features" className="space-y-3">
          {draft.features.map((f) => (
            <li key={f.feature} className="rounded-xl border border-border-soft">
              <Toggle label={featureName(f.feature)} on={f.enabled} disabled={!canChange || !draft.clinicEnabled} onChange={(on) => setFeature(f.feature, { enabled: on })} />
              {f.roles && (
                <fieldset className="border-t border-border-soft px-3 pb-2 pt-2">
                  <legend className="sr-only">{`${featureName(f.feature)} by role`}</legend>
                  <p className="pb-1 text-xs text-ink-muted">On for these roles</p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
                    {ROLES.map((r) => (
                      <Toggle
                        key={r}
                        label={roleName(r)}
                        name={`${featureName(f.feature)} for ${roleName(r).toLowerCase()}`}
                        on={f.roles!.includes(r)}
                        // At least one role stays on (the server refuses an empty list, #597): the
                        // last one can't be unticked; the feature's own switch turns it off for all.
                        disabled={!canChange || !f.enabled || !draft.clinicEnabled || (f.roles!.length === 1 && f.roles![0] === r)}
                        onChange={(on) => setFeature(f.feature, { role: [r, on] })}
                      />
                    ))}
                  </div>
                  {f.roles.length === 1 && f.enabled && draft.clinicEnabled && (
                    <p className="pt-1 text-xs text-ink-muted">Keep at least one role. To turn {featureName(f.feature)} off for everyone, use its switch above.</p>
                  )}
                </fieldset>
              )}
              {f.updatedAt && <p className="px-3 pb-2 text-xs text-ink-muted">Last changed {when(f.updatedAt)}</p>}
            </li>
          ))}
        </ul>
        <p className="text-xs text-ink-muted">Changes are audited and apply from the next AI request. Work already done stays readable.</p>
        {canChange ? (
          <div className="flex flex-wrap gap-3">
            <Button size="lg" disabled={changes.length === 0} onClick={() => setConfirming(true)}>
              Save
            </Button>
            <Button size="lg" variant="outline" disabled={changes.length === 0} onClick={() => (setDraft(loaded.was), setReason(''))}>
              Undo changes
            </Button>
          </div>
        ) : (
          <p className="text-sm text-ink-muted">Only an administrator can change these settings.</p>
        )}
      </div>
    )

  return (
    <Card>
      <CardHeader icon={Sparkles} title="AI features" subtitle="Turn the clinic’s AI features on or off, and choose the roles that get them." />
      <CardBody className="space-y-4">{body}</CardBody>
      <Modal
        open={confirming}
        onClose={busy ? undefined : () => setConfirming(false)}
        title="Save these changes?"
        description="They apply from the next AI request and are recorded in the audit trail."
        footer={
          <>
            <Button variant="outline" onClick={() => setConfirming(false)} disabled={busy}>
              Keep editing
            </Button>
            <Button loading={busy} disabled={Boolean(reasonError)} onClick={() => void save()}>
              Save
            </Button>
          </>
        }
      >
        <ul aria-label="Changes to save" className="list-disc space-y-1 pl-5 text-sm text-ink">
          {changes.map((c) => (
            <li key={c.text}>{c.text}</li>
          ))}
        </ul>
        {reasonNeeded && (
          <div className="pt-3">
            {/* D126: voice input on the reason, behind VITE_FEATURE_DICTATION_FIELDS; off, the box is as before. */}
            {dictationEnabled() ? (
              <DictationField id="ai-settings-reason" name="reason" label="Why is it turned off?" required value={reason} onChange={setReason} maxLength={REASON_MAX} {...(reasonError ? { error: reasonError } : {})} />
            ) : (
              <TextAreaField id="ai-settings-reason" name="reason" label="Why is it turned off?" required value={reason} onChange={setReason} maxLength={REASON_MAX} {...(reasonError ? { error: reasonError } : {})} />
            )}
          </div>
        )}
      </Modal>
    </Card>
  )
}
