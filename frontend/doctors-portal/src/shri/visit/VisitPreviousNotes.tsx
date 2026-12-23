/**
 * W4 (#635): the chart column's previous notes in the visit workspace, behind
 * VITE_FEATURE_PREVIOUS_NOTES. Filters by kind, author and this visit answer at once (one read of
 * the list); pressing a note opens its text in the side panel, beside the visit. An outside record
 * shows who sent it. Read only, from shri-health/previousNotes.ts; every day is the clinic's.
 */

import { FileText, RotateCcw } from 'lucide-react'
import { Component, Suspense, useId, useState, type ReactNode } from 'react'

import { ApiError } from '../../../../src/api/client'
import type { NoteKind, PatientNote } from '../../../../src/api/generated/model'
import { formatClinicDateTime, formatDate } from '../../../shri-health/format'
import {
  authorsOf,
  filterNotes,
  KIND_LABELS,
  kindsOf,
  noFilter,
  noteDay,
  refreshNote,
  refreshPatientNotes,
  statusWord,
  useNoteText,
  usePatientNotes,
  type NoteFilter,
} from '../../../shri-health/previousNotes'
import { EmptyState } from '../ui/EmptyState'
import { Select } from '../ui/forms'
import { Pill } from '../ui/primitives'

import { useSidePanel } from './SidePanel'

const TAP = 'max-[1023px]:min-h-[44px]'

export function VisitPreviousNotes({ patientId, encounterId, onOpened }: { patientId: string; encounterId: string; onOpened?: () => void }) {
  return (
    <section aria-label="Previous notes" className="flex flex-col gap-[8px]">
      <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">Previous notes</h3>
      <ReadBoundary what="notes" onRetry={() => refreshPatientNotes(patientId)}>
        <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading previous notes…</p>}>
          <NotesList patientId={patientId} encounterId={encounterId} onOpened={onOpened} />
        </Suspense>
      </ReadBoundary>
    </section>
  )
}

function NotesList({ patientId, encounterId, onOpened }: { patientId: string; encounterId: string; onOpened?: () => void }) {
  const notes = usePatientNotes(patientId)
  const [filter, setFilter] = useState<NoteFilter>({})
  const authorField = useId()
  const panel = useSidePanel()
  if (notes.denied) return <p className="text-[13px] text-sh-text-2">Your role can’t read notes.</p>
  if (notes.items.length === 0) return <EmptyState compact icon={FileText} why="No previous notes on file yet." />

  const kinds = kindsOf(notes.items)
  const authors = authorsOf(notes.items)
  const shown = filterNotes(notes.items, filter)
  const setKind = (kind?: NoteKind) => setFilter((f) => ({ ...f, kind }))
  const open = (n: PatientNote) => {
    panel.open({ title: n.title, content: <NoteReader note={n} /> })
    onOpened?.()
  }

  return (
    <div className="flex flex-col gap-[10px]">
      <div role="group" aria-label="Filter notes" className="flex flex-wrap gap-[6px]">
        <Pill size="sm" variant={filter.kind ? 'inner' : 'primary'} aria-pressed={!filter.kind} className={TAP} onClick={() => setKind(undefined)}>
          All kinds
        </Pill>
        {kinds.map((k) => (
          <Pill key={k} size="sm" variant={filter.kind === k ? 'primary' : 'inner'} aria-pressed={filter.kind === k} className={TAP} onClick={() => setKind(filter.kind === k ? undefined : k)}>
            {KIND_LABELS[k]}
          </Pill>
        ))}
        <Pill
          size="sm"
          variant={filter.encounterId ? 'primary' : 'inner'}
          aria-pressed={!!filter.encounterId}
          className={TAP}
          onClick={() => setFilter((f) => ({ ...f, encounterId: f.encounterId ? undefined : encounterId }))}
        >
          This visit
        </Pill>
      </div>
      {authors.length > 1 && (
        <div className="flex flex-col gap-[4px]">
          <label htmlFor={authorField} className="text-[12px] font-semibold text-sh-text-2">
            Author
          </label>
          <Select id={authorField} className="h-[44px] text-[14px]" value={filter.authorId ?? ''} onChange={(e) => setFilter((f) => ({ ...f, authorId: e.target.value || undefined }))}>
            <option value="">All authors</option>
            {authors.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </Select>
        </div>
      )}
      <p aria-live="polite" className="text-[12px] text-sh-text-2">
        {shown.length === notes.items.length ? `${shown.length} ${shown.length === 1 ? 'note' : 'notes'}` : `${shown.length} of ${notes.items.length} notes`}
      </p>
      {shown.length === 0 ? (
        <div className="flex flex-col items-start gap-[8px] rounded-[14px] bg-sh-inner px-[12px] py-[10px]">
          <p className="text-[13px] text-sh-text-2">No notes match these filters.</p>
          {!noFilter(filter) && (
            <Pill size="sm" variant="control" icon={RotateCcw} className={TAP} onClick={() => setFilter({})}>
              Clear filters
            </Pill>
          )}
        </div>
      ) : (
        <ul className="flex flex-col gap-[8px]">
          {shown.map((n) => (
            <li key={n.id}>
              {n.source.type === 'outside' ? (
                <div className="flex min-h-[44px] w-full flex-col gap-[2px] rounded-[14px] bg-sh-inner px-[12px] py-[8px]">
                  <NoteLine note={n} />
                </div>
              ) : (
                <button type="button" onClick={() => open(n)} className="flex min-h-[44px] w-full flex-col gap-[2px] rounded-[14px] bg-sh-inner px-[12px] py-[8px] text-left hover:bg-sh-hover">
                  <NoteLine note={n} />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function NoteLine({ note: n }: { note: PatientNote }) {
  const word = statusWord(n)
  const who = n.source.type === 'outside' ? `From ${n.source.name ?? 'another organization'}` : n.author?.displayName
  return (
    <>
      <span className="flex w-full items-center justify-between gap-[8px]">
        <span className="min-w-0 truncate text-[14px] font-semibold text-sh-text">{n.title}</span>
        {word && <span className={`shrink-0 text-[12px] font-semibold ${n.status === 'amended' ? 'text-sh-text-2' : 'text-sh-warn-fg'}`}>{word}</span>}
      </span>
      <span className="text-[12px] tabular-nums text-sh-text-2">
        {formatDate(noteDay(n))}
        {who ? ` · ${who}` : ''}
        {n.aiAssisted ? ' · AI-assisted' : ''}
      </span>
    </>
  )
}

function NoteReader({ note }: { note: PatientNote }) {
  return (
    <ReadBoundary what="note" onRetry={() => refreshNote(note.id)}>
      <Suspense fallback={<p className="text-[13px] text-sh-text-2">Reading the note…</p>}>
        <NoteText note={note} />
      </Suspense>
    </ReadBoundary>
  )
}

function NoteText({ note }: { note: PatientNote }) {
  const full = useNoteText(note.id)
  const sections = [...full.sections].filter((s) => s.text.trim()).sort((a, b) => a.sequence - b.sequence)
  const signed = full.signedAt ? `Signed ${formatClinicDateTime(full.signedAt)}${full.signedBy ? ` by ${full.signedBy.displayName}` : ''}` : 'Not signed yet'
  return (
    <article className="flex flex-col gap-[12px] text-[14px] text-sh-text">
      <p className="text-[12px] text-sh-text-2">
        {full.author.displayName} · {signed}
        {full.aiAssisted ? ' · AI-assisted' : ''}
      </p>
      {sections.length === 0 && <p className="text-sh-text-2">This note has no text.</p>}
      {sections.map((s) => (
        <section key={s.id} className="flex flex-col gap-[4px]">
          <h4 className="text-[13px] font-semibold text-sh-text">{s.title}</h4>
          <p className="whitespace-pre-wrap">{s.text}</p>
        </section>
      ))}
      {full.addenda.map((a) => (
        <section key={a.id} className="flex flex-col gap-[4px] rounded-[12px] bg-sh-inner px-[12px] py-[10px]">
          <h4 className="text-[13px] font-semibold text-sh-text">Addendum</h4>
          <p className="text-[12px] text-sh-text-2">
            {a.author.displayName} · {formatClinicDateTime(a.signedAt)}
          </p>
          <p className="whitespace-pre-wrap">{a.text}</p>
        </section>
      ))}
    </article>
  )
}

/** A read that failed: a 403 says so; anything else offers Try again. */
class ReadBoundary extends Component<{ what: 'notes' | 'note'; onRetry: () => void; children: ReactNode }, { error: unknown }> {
  state: { error: unknown } = { error: null }
  static getDerivedStateFromError(error: unknown) {
    return { error }
  }
  render() {
    const { error } = this.state
    if (!error) return this.props.children
    const forbidden = error instanceof ApiError && error.status === 403
    const subject = this.props.what === 'notes' ? 'this patient’s notes' : 'this note'
    return (
      <div role="alert" className="flex flex-col items-start gap-[8px] text-[13px] text-sh-text">
        <p>{forbidden ? `You don’t have access to ${subject}.` : `${this.props.what === 'notes' ? 'The notes' : 'The note'} could not be loaded.`}</p>
        {!forbidden && (
          <Pill size="sm" variant="control" icon={RotateCcw} className={TAP} onClick={() => { this.props.onRetry(); this.setState({ error: null }) }}>
            Try again
          </Pill>
        )}
      </div>
    )
  }
}
