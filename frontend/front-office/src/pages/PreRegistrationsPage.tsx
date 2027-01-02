import { ClipboardCheck, ClipboardList } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { PreRegistration } from '../../../src/api/generated/model'
import { useOptionalSession } from '../../../src/api/session'
import { requestTime } from '../../shri-health/admin/passwordResets'
import { problemMessage } from '../../shri-health/client'
import {
  accept,
  acceptErrors,
  ID_DOCUMENTS,
  initialForm,
  loadPending,
  nameOf,
  reject,
  REJECT_REASONS,
  rejectErrors,
  toAccept,
  toReject,
  usDate,
  type AcceptForm,
  type AcceptOutcome,
  type ListOutcome,
  type RejectForm,
  type RejectOutcome,
} from '../../shri-health/preRegistration'
import { loadHomeFacilities, type Option } from '../../shri-health/registration'
import { PageHeader } from '../components/layout/PageHeader'
import { PatientsTabs } from '../components/patient/PatientsTabs'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { DictationField } from '../components/ui/DictationField'
import { SelectField } from './register/fields'

export interface PreRegistrationHandlers {
  load: () => Promise<ListOutcome>
  accept: (id: string, form: AcceptForm, severalFacilities: boolean) => Promise<AcceptOutcome>
  facilities: (userFacilityIds: readonly string[]) => Promise<Option[]>
  reject: (id: string, form: RejectForm) => Promise<RejectOutcome>
}

const LIVE: PreRegistrationHandlers = {
  load: loadPending,
  accept: (id, form, several) => accept(id, toAccept(form, several)),
  facilities: loadHomeFacilities,
  reject: (id, form) => reject(id, toReject(form)),
}

/** Patients ▸ Pre-registrations (#748, D138): portal sign-ups waiting for the front desk. */
export function PreRegistrationsPage() {
  return (
    <>
      <PageHeader title="Patients" tabs={<PatientsTabs />} />
      <div className="mt-4 sm:mt-5">
        <PreRegistrationsPanel handlers={LIVE} />
      </div>
    </>
  )
}

export function PreRegistrationsPanel({ handlers }: { handlers: PreRegistrationHandlers }) {
  const session = useOptionalSession()
  const userFacilityIds = session?.state.status === 'signed-in' ? session.state.session.user.facilityIds : []
  const [list, setList] = useState<ListOutcome | 'loading'>('loading')
  const [open, setOpen] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  const reload = useCallback(() => {
    setList('loading')
    void handlers.load().then(setList)
  }, [handlers])
  useEffect(reload, [reload])

  let body
  if (list === 'loading') body = <p className="text-sm text-ink-subtle" role="status">Loading pre-registrations…</p>
  else if (list.kind === 'denied') body = <Alert tone="warning" title="Your role can't see pre-registrations." />
  else if (list.kind === 'failed')
    body = (
      <Alert tone="critical" title="Couldn't read the pre-registrations.">
        <Button variant="secondary" size="sm" className="mt-2 min-h-11" onClick={reload}>
          Retry
        </Button>
      </Alert>
    )
  else if (list.items.length === 0)
    body = <EmptyState icon={ClipboardCheck} title="No pre-registrations waiting" description="New sign-ups from the patient portal appear here." />
  else
    body = (
      <ul className="flex flex-col gap-3">
        {list.items.map((p) => (
          <li key={p.id} className="rounded-2xl bg-surface-2 p-3.5">
            <Row p={p} open={open === p.id} onToggle={() => setOpen(open === p.id ? null : p.id)} />
            {open === p.id ? (
              <AcceptPanel
                p={p}
                userFacilityIds={userFacilityIds}
                handlers={handlers}
                onDone={(message) => {
                  setDone(message)
                  setOpen(null)
                  reload()
                }}
              />
            ) : null}
          </li>
        ))}
      </ul>
    )

  return (
    <Card accentTone="teal">
      <CardHeader icon={ClipboardList} iconTone="teal" title="Pre-registrations" subtitle="Check the patient's photo ID, then accept to create the chart." />
      <CardBody>
        {done ? (
          <div className="mb-3">
            <Alert tone="stable" live title={done} />
          </div>
        ) : null}
        {body}
      </CardBody>
    </Card>
  )
}

function Row({ p, open, onToggle }: { p: PreRegistration; open: boolean; onToggle: () => void }) {
  const name = nameOf(p)
  return (
    <div className="flex items-start justify-between gap-3">
      <div className="min-w-0 flex-1">
        <p className="font-semibold text-ink">{name}</p>
        <p className="text-sm text-ink-subtle">
          Born {usDate(p.details?.birthDate as unknown as string)} · Sent {requestTime(p.submittedAt)}
          {p.details?.reasonForVisit ? ` · ${p.details.reasonForVisit}` : ''}
        </p>
      </div>
      <Button variant={open ? 'ghost' : 'secondary'} size="sm" className="min-h-11" aria-expanded={open} aria-label={`${open ? 'Close' : 'Review'} ${name}`} onClick={onToggle}>
        {open ? 'Close' : 'Review'}
      </Button>
    </div>
  )
}

function AcceptPanel({
  p,
  userFacilityIds,
  handlers,
  onDone,
}: {
  p: PreRegistration
  userFacilityIds: readonly string[]
  handlers: PreRegistrationHandlers
  onDone: (message: string) => void
}) {
  const several = userFacilityIds.length > 1
  const [form, setForm] = useState<AcceptForm>(() => initialForm(userFacilityIds))
  const [facilities, setFacilities] = useState<Option[] | 'loading' | 'failed'>(several ? 'loading' : [])
  const [duplicate, setDuplicate] = useState(false)
  const [tried, setTried] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [rejectForm, setRejectForm] = useState<RejectForm>({ reasonCode: '', reasonText: '' })

  const facilityKey = userFacilityIds.join(',')
  const readFacilities = useCallback(() => {
    if (!several) return
    setFacilities('loading')
    handlers.facilities(facilityKey.split(',')).then(setFacilities, () => setFacilities('failed'))
  }, [handlers, several, facilityKey])
  useEffect(readFacilities, [readFacilities])

  const errors = acceptErrors(form, several, duplicate)
  const set = (patch: Partial<AcceptForm>) => setForm((f) => ({ ...f, ...patch }))
  const ids = `prereg-${p.id}`

  async function submit() {
    setTried(true)
    if (Object.keys(errors).length > 0 || busy) return
    setBusy(true)
    setProblem(null)
    const out = await handlers.accept(p.id, form, several)
    setBusy(false)
    if (out.kind === 'done') onDone(`${nameOf(p)} is registered.`)
    else if (out.kind === 'duplicate') {
      setDuplicate(true)
      setTried(false)
    } else if (out.kind === 'denied') setProblem("Your role can't accept pre-registrations.")
    else if (out.kind === 'gone') setProblem('Someone else already handled this pre-registration. Close it and reload the list.')
    else setProblem(`Couldn't accept it. ${problemMessage(out.error)}`)
  }

  const rejectProblems = rejectErrors(rejectForm)
  async function submitReject() {
    setTried(true)
    if (Object.keys(rejectProblems).length > 0 || busy) return
    setBusy(true)
    setProblem(null)
    const out = await handlers.reject(p.id, rejectForm)
    setBusy(false)
    if (out.kind === 'done') onDone(`${nameOf(p)}'s pre-registration is rejected. Nothing is sent to them.`)
    else if (out.kind === 'denied') setProblem("Your role can't reject pre-registrations.")
    else if (out.kind === 'gone') setProblem('Someone else already handled this pre-registration. Close it and reload the list.')
    else setProblem(`Couldn't reject it. ${problemMessage(out.error)}`)
  }

  if (rejecting)
    return (
      <div className="mt-3 flex flex-col gap-3 border-t border-border-soft pt-3">
        <SelectField
          id={`${ids}-reject`}
          name="rejectReason"
          label="Reason for rejecting"
          required
          placeholder="Select a reason"
          value={rejectForm.reasonCode}
          onChange={(v) => setRejectForm((f) => ({ ...f, reasonCode: v as RejectForm['reasonCode'] }))}
          error={tried ? rejectProblems.reasonCode : undefined}
          options={REJECT_REASONS}
        />
        <DictationField
          id={`${ids}-reject-text`}
          name="rejectText"
          label="More detail"
          required={rejectForm.reasonCode === 'other'}
          maxLength={500}
          value={rejectForm.reasonText}
          onChange={(v) => setRejectForm((f) => ({ ...f, reasonText: v }))}
          error={tried ? rejectProblems.reasonText : undefined}
        />
        <p className="text-sm text-ink-subtle">Nothing is sent to the person. The request is deleted after 30 days.</p>
        {problem ? <Alert tone="critical" live title={problem} /> : null}
        <div className="flex flex-wrap gap-2">
          <Button variant="danger" className="min-h-11" loading={busy} onClick={() => void submitReject()}>
            Reject pre-registration
          </Button>
          <Button variant="ghost" className="min-h-11" disabled={busy} onClick={() => { setRejecting(false); setTried(false); setProblem(null) }}>
            Back
          </Button>
        </div>
      </div>
    )

  return (
    <div className="mt-3 flex flex-col gap-3 border-t border-border-soft pt-3">
      <SelectField
        id={`${ids}-id`}
        name="idDocumentType"
        label="Photo ID checked"
        required
        placeholder="Select ID"
        value={form.idDocumentType}
        onChange={(v) => set({ idDocumentType: v as AcceptForm['idDocumentType'] })}
        error={tried ? errors.idDocumentType : undefined}
        options={ID_DOCUMENTS}
      />
      {several ? (
        facilities === 'failed' ? (
          <Alert tone="critical" title="Couldn't read your facilities.">
            <Button variant="secondary" size="sm" className="mt-2 min-h-11" onClick={readFacilities}>
              Retry
            </Button>
          </Alert>
        ) : (
          <SelectField
            id={`${ids}-facility`}
            name="homeFacility"
            label="Home facility"
            required
            placeholder={facilities === 'loading' ? 'Loading…' : 'Select home facility'}
            value={form.homeFacilityId}
            onChange={(v) => set({ homeFacilityId: v })}
            error={tried ? errors.homeFacilityId : undefined}
            options={facilities === 'loading' ? [] : facilities}
          />
        )
      ) : null}
      {duplicate ? (
        <>
          <Alert tone="warning" title="This may be a patient who is already registered.">
            Search Patients first. If it's a different person, say why and accept again.
          </Alert>
          <DictationField
            id={`${ids}-reason`}
            name="overrideReason"
            label="Why it's a different patient"
            required
            maxLength={500}
            value={form.overrideReason}
            onChange={(v) => set({ overrideReason: v })}
            error={tried ? errors.overrideReason : undefined}
          />
        </>
      ) : null}
      {problem ? <Alert tone="critical" live title={problem} /> : null}
      <div className="flex flex-wrap gap-2">
        <Button className="min-h-11" loading={busy} onClick={() => void submit()}>
          {duplicate ? 'Accept anyway' : 'Accept and register'}
        </Button>
        <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => { setRejecting(true); setTried(false); setProblem(null) }}>
          Reject
        </Button>
      </div>
    </div>
  )
}
