/**
 * S-06-22 · Media — `/patient/:id/media` (#635 W11): the patient's documents and media (scans filed
 * with a cover sheet, uploads, faxes, outside records), each opened through a one-time link (D105).
 * For staff who may file documents: "Print cover sheet" makes the patient's one-page sheet with its
 * eight-character code, and "File a scan" files a scanned stack by the code typed from its sheet.
 * With the API and VITE_FEATURE_MEDIA_TAB=on only (shri-health/media.ts); never sample data.
 */
import { FilePlus2, FileText, FolderOpen, Printer, ScanLine } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import type { Patient } from '@/data/kit'
import type { CoverSheet, Document, DocumentCategory } from '../../../../src/api/generated/model'
import type { UploadStage } from '../../../../src/features/patients/insurance/cardPhotos'
import { clinicNow, formatDate } from '../../../shri-health/format'
import {
  CATEGORY_LABEL,
  codeProblem,
  fileLink,
  FILING_CATEGORIES,
  fileProblem,
  fileWithSheet,
  findCoverSheet,
  keepsKey,
  loadPatientDocuments,
  makeCoverSheet,
  openProblem,
  originLabel,
  printedCode,
  scanFileProblem,
  sheetProblem,
  uploadScan,
  type MediaList,
} from '../../../shri-health/media'
import { hasPermission } from '../../../shri-health/opd'
import { Alert } from '../ui/Alert'
import { Dialog } from '../ui/Dialog'
import { EmptyState } from '../ui/EmptyState'
import { Field, Select, TextInput } from '../ui/forms'
import { Pill } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'
import { RecordFrame } from './RecordFrame'
import { RecordRow, RecordRows, SectionCard } from './recordUi'

/** Controls are 44 px tall below 1024 (touch), 40 px above. */
const TAP = 'max-[1023px]:h-[44px]'

export function MediaPage() {
  const { id } = useParams()
  return (
    <RecordFrame id={id} section="media">
      {(p) => <Media patient={p} />}
    </RecordFrame>
  )
}

type Loaded = { state: 'loading' } | { state: 'error' } | ({ state: 'ready' } & MediaList)

export function Media({ patient: p }: { patient: Patient }) {
  const [list, setList] = useState<Loaded>({ state: 'loading' })
  const [dialog, setDialog] = useState<'sheet' | 'scan' | null>(null)
  const canFile = hasPermission('documents:create')

  const load = useCallback(() => {
    setList({ state: 'loading' })
    loadPatientDocuments(p.id).then(
      (r) => setList({ state: 'ready', ...r }),
      () => setList({ state: 'error' }),
    )
  }, [p.id])
  useEffect(load, [load])

  const actions = canFile ? (
    <div className="flex flex-wrap gap-[8px]">
      <Pill size="lg" variant="control" icon={Printer} className={TAP} onClick={() => setDialog('sheet')}>
        Print cover sheet
      </Pill>
      <Pill size="lg" variant="primary" icon={ScanLine} className={TAP} onClick={() => setDialog('scan')}>
        File a scan
      </Pill>
    </div>
  ) : undefined

  return (
    <div className="flex flex-col gap-[16px]">
      <SectionCard
        title="Documents and media"
        icon={FolderOpen}
        tone="accent"
        count={list.state === 'ready' && !list.denied ? list.items.length : undefined}
        right={actions}
      >
        {list.state === 'loading' ? (
          <p role="status" className="py-[8px] text-[14px] text-sh-text-2">
            Loading documents…
          </p>
        ) : list.state === 'error' ? (
          <Alert
            tone="crit"
            role="alert"
            title="Couldn't load the documents."
            action={
              <Pill size="lg" variant="control" className={TAP} onClick={load}>
                Try again
              </Pill>
            }
          />
        ) : list.denied ? (
          <EmptyState compact icon={FolderOpen} why="Your role can't read this patient's documents." />
        ) : list.items.length === 0 ? (
          <EmptyState
            compact
            icon={FileText}
            why={canFile ? 'No documents yet. Print a cover sheet, scan the pages under it, then file the scan here.' : 'No documents have been filed for this patient yet.'}
          />
        ) : (
          <>
            <RecordRows>
              {list.items.map((d) => (
                <DocumentRow key={d.id} doc={d} />
              ))}
            </RecordRows>
            {list.more && <p className="mt-[12px] text-[13px] text-sh-text-2">Showing the newest {list.items.length} documents.</p>}
          </>
        )}
      </SectionCard>
      {dialog === 'sheet' && <CoverSheetDialog patient={p} onClose={() => setDialog(null)} />}
      {dialog === 'scan' && (
        <FileScanDialog
          patient={p}
          onClose={() => setDialog(null)}
          onFiled={() => {
            load()
          }}
        />
      )}
    </div>
  )
}

/**
 * Opens a file's one-time link in a new tab. The tab is opened on the click (so no pop-up blocker
 * stops it) and pointed at the link once it is made; on a refusal it is closed and the reason shown.
 */
async function openFile(fileId: string): Promise<string | null> {
  const tab = window.open('', '_blank')
  try {
    const url = await fileLink(fileId)
    if (tab) {
      tab.opener = null
      tab.location.href = url
    } else {
      window.location.assign(url)
    }
    return null
  } catch (e) {
    tab?.close()
    return openProblem(e)
  }
}

function DocumentRow({ doc }: { doc: Document }) {
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const open = async () => {
    setBusy(true)
    setProblem(await openFile(doc.fileId))
    setBusy(false)
  }
  return (
    <RecordRow
      primary={doc.title}
      detail={
        <>
          {[CATEGORY_LABEL[doc.category] ?? 'Other', formatDate(doc.documentDate), originLabel(doc.origin)].join(' · ')}
          {problem && (
            <span role="alert" className="mt-[4px] block text-sh-crit-fg">
              {problem}
            </span>
          )}
        </>
      }
      right={
        <Pill size="lg" variant="control" className={TAP} disabled={busy} onClick={open} aria-label={`Open ${doc.title}`}>
          {busy ? 'Opening…' : 'Open'}
        </Pill>
      }
    />
  )
}

const CATEGORIES = Object.keys(CATEGORY_LABEL) as DocumentCategory[]

const patientName = (p: Patient) => p.name

/** Makes the patient's cover sheet, then offers its PDF to print. */
function CoverSheetDialog({ patient: p, onClose }: { patient: Patient; onClose: () => void }) {
  const fieldId = useId()
  const key = useRef(crypto.randomUUID())
  const [category, setCategory] = useState<DocumentCategory | ''>('')
  const [sheet, setSheet] = useState<CoverSheet | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const make = async () => {
    setBusy(true)
    setProblem(null)
    try {
      setSheet(await makeCoverSheet(p.id, category || undefined, key.current))
    } catch {
      setProblem("Couldn't make the cover sheet. Try again.")
    }
    setBusy(false)
  }
  const print = async () => {
    if (sheet) setProblem(await openFile(sheet.fileId))
  }

  return (
    <Dialog
      open
      onClose={onClose}
      title="Print cover sheet"
      subtitle={patientName(p)}
      icon={Printer}
      width={520}
      footer={
        <div className="flex flex-wrap justify-end gap-[8px]">
          <Pill size="lg" variant="ghost" className={TAP} onClick={onClose}>
            {sheet ? 'Done' : 'Cancel'}
          </Pill>
          {sheet ? (
            <Pill size="lg" variant="primary" icon={Printer} className={TAP} onClick={print}>
              Open the sheet to print
            </Pill>
          ) : (
            <Pill size="lg" variant="primary" className={TAP} disabled={busy} onClick={make}>
              {busy ? 'Making…' : 'Make cover sheet'}
            </Pill>
          )}
        </div>
      }
    >
      <div className="flex flex-col gap-[14px]">
        {sheet ? (
          <div className="flex flex-col items-start gap-[6px] rounded-[16px] bg-sh-inner p-[16px]">
            <span className="text-[13px] text-sh-text-2">Code on the sheet</span>
            <span className="font-mono text-[28px] font-semibold tracking-[0.08em] text-sh-text">{printedCode(sheet.code)}</span>
            <span className="text-[13px] text-sh-text-2">
              {sheet.category ? `${CATEGORY_LABEL[sheet.category]} · ` : ''}Files one scan; expires {formatDate(sheet.expiresAt)}.
            </span>
          </div>
        ) : (
          <>
            <p className="text-[14px]/[1.5] text-sh-text-2">Put the printed sheet on top of the paper pages, scan them together, then file the scan with the code.</p>
            <Field label="Document type (optional)" htmlFor={fieldId}>
              <Select id={fieldId} className={TAP} value={category} onChange={(e) => setCategory(e.target.value as DocumentCategory | '')}>
                <option value="">Choose when filing</option>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {CATEGORY_LABEL[c]}
                  </option>
                ))}
              </Select>
            </Field>
          </>
        )}
        {problem && <Alert tone="crit" role="alert" title={problem} />}
      </div>
    </Dialog>
  )
}

/** Today's date in the clinic's time zone, `YYYY-MM-DD`: a document can't be dated later. */
function todayInClinic(): string {
  const d = clinicNow()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

const STAGE_WORDS: Record<UploadStage, string> = {
  preparing: 'Preparing the scan…',
  uploading: 'Uploading the scan…',
  checking: 'Checking the scan…',
  attaching: 'Filing the scan…',
}

/** Files a scan by the code typed from its sheet: look the code up, confirm whose it is, upload, file. */
function FileScanDialog({ patient: p, onClose, onFiled }: { patient: Patient; onClose: () => void; onFiled: () => void }) {
  const codeId = useId()
  const fileId = useId()
  const titleId = useId()
  const dateId = useId()
  const categoryId = useId()
  // One key per filing; replaced after any refusal from the server (core replays stored 4xx answers).
  const key = useRef(crypto.randomUUID())
  // The uploaded scan, kept while the same file stays chosen, so a retry doesn't upload it again.
  const uploaded = useRef<{ file: File; fileId: string } | null>(null)
  const [category, setCategory] = useState<DocumentCategory | ''>('')
  const [code, setCode] = useState('')
  const [codeError, setCodeError] = useState<string | null>(null)
  const [sheet, setSheet] = useState<CoverSheet | null>(null)
  const [looking, setLooking] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const [documentDate, setDocumentDate] = useState('')
  const [stage, setStage] = useState<UploadStage | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [filed, setFiled] = useState<Document | null>(null)

  const blocked = sheet ? sheetProblem(sheet, p.id) : null

  const lookUp = async () => {
    const bad = codeProblem(code)
    setCodeError(bad)
    setSheet(null)
    if (bad) return
    setLooking(true)
    const r = await findCoverSheet(code)
    setLooking(false)
    if (r.ok) setSheet(r.sheet)
    else setCodeError(r.message)
  }

  const file_ = async () => {
    if (!sheet || blocked) return
    if (!file) {
      setFileError('Choose the scanned file.')
      return
    }
    setProblem(null)
    try {
      if (uploaded.current?.file !== file) uploaded.current = { file, fileId: await uploadScan(file, setStage) }
      setStage('attaching')
      const doc = await fileWithSheet(sheet, uploaded.current.fileId, { title: title.trim(), documentDate, ...(category ? { category } : {}) }, key.current)
      setFiled(doc)
      onFiled()
    } catch (e) {
      if (!keepsKey(e)) key.current = crypto.randomUUID()
      setProblem(fileProblem(e))
    }
    setStage(null)
  }

  const s = sheet?.patient
  return (
    <Dialog
      open
      onClose={onClose}
      title="File a scan"
      subtitle={patientName(p)}
      icon={ScanLine}
      width={560}
      footer={
        <div className="flex flex-wrap justify-end gap-[8px]">
          <Pill size="lg" variant="ghost" className={TAP} onClick={onClose}>
            {filed ? 'Done' : 'Cancel'}
          </Pill>
          {!filed && sheet && !blocked && (
            <Pill size="lg" variant="primary" icon={FilePlus2} className={TAP} disabled={stage !== null} onClick={file_}>
              File the scan
            </Pill>
          )}
        </div>
      }
    >
      {filed ? (
        <Alert tone="info" role="status" title={`Filed "${filed.title}" to ${patientName(p)}'s chart.`} />
      ) : (
        <div className="flex flex-col gap-[14px]">
          <Field label="Code on the cover sheet" htmlFor={codeId} required error={codeError ?? undefined} hint="The 8 letters and numbers printed on the sheet.">
            <div className="flex flex-wrap gap-[8px]">
              <TextInput
                id={codeId}
                className={`min-w-[180px] flex-1 font-mono uppercase tracking-[0.08em] ${TAP}`}
                value={code}
                autoComplete="off"
                spellCheck={false}
                maxLength={12}
                aria-invalid={codeError ? true : undefined}
                onChange={(e) => {
                  setCode(e.target.value)
                  // The details shown always match the code typed.
                  setSheet(null)
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') void lookUp()
                }}
              />
              <Pill size="lg" variant="control" className={TAP} disabled={looking} onClick={lookUp}>
                {looking ? 'Looking up…' : 'Look up'}
              </Pill>
            </div>
          </Field>
          {s && (
            <div className="flex flex-col gap-[2px] rounded-[16px] bg-sh-inner p-[14px]" aria-live="polite">
              <span className="text-[15px] font-semibold text-sh-text">
                {[...(s.name.given ?? []), s.name.family].join(' ')}
                {s.restricted ? ' · Restricted chart' : ''}
              </span>
              <span className="text-[13px] tabular-nums text-sh-text-2">
                {[s.birthDate ? `DOB ${formatDate(s.birthDate)}` : null, `MRN ${s.mrn}`, sheet?.category ? CATEGORY_LABEL[sheet.category] : null].filter(Boolean).join(' · ')}
              </span>
              {blocked && (
                <span role="alert" className="mt-[4px] text-[14px] text-sh-crit-fg">
                  {blocked}
                </span>
              )}
            </div>
          )}
          {sheet && !blocked && (
            <>
              <Field label="Scanned file" htmlFor={fileId} required error={fileError ?? undefined} hint="PDF, JPEG, PNG or TIFF, up to 25 MB.">
                <input
                  id={fileId}
                  type="file"
                  accept="application/pdf,image/jpeg,image/png,image/tiff"
                  className="min-h-[44px] text-[14px] text-sh-text file:mr-[12px] file:h-[40px] file:rounded-full file:border-0 file:bg-sh-control file:px-[16px] file:text-[13px] file:text-sh-text"
                  onChange={(e) => {
                    const f = e.target.files?.[0] ?? null
                    setFile(f)
                    setFileError(f ? scanFileProblem(f) : null)
                    if (f && scanFileProblem(f)) setFile(null)
                  }}
                />
              </Field>
              {!sheet.category && (
                <Field label="Document type" htmlFor={categoryId} hint="The sheet doesn't name one.">
                  <Select id={categoryId} className={TAP} value={category} onChange={(e) => setCategory(e.target.value as DocumentCategory | '')}>
                    <option value="">Other</option>
                    {FILING_CATEGORIES.filter((c) => c !== 'other').map((c) => (
                      <option key={c} value={c}>
                        {CATEGORY_LABEL[c]}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
              <div className="grid grid-cols-1 gap-[14px] sm:grid-cols-2">
                <VoiceField id={titleId} label="Title (optional)" mic="flag" singleLine value={title} maxLength={200} onChange={setTitle} />
                <Field label="Document date (optional)" htmlFor={dateId}>
                  <TextInput id={dateId} type="date" className={TAP} value={documentDate} max={todayInClinic()} onChange={(e) => setDocumentDate(e.target.value)} />
                </Field>
              </div>
            </>
          )}
          {stage && (
            <p role="status" className="text-[14px] text-sh-text-2">
              {STAGE_WORDS[stage]}
            </p>
          )}
          {problem && <Alert tone="crit" role="alert" title={problem} />}
        </div>
      )}
    </Dialog>
  )
}
