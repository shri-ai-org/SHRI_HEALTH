/**
 * §5.8 — the doctor's own reminders: the old build's to-do notes (voice notes
 * attached to no patient, `useClinical` under `UNATTACHED`). Only the mic and +
 * add one; ticking strikes it through; delete is immediate and says what went,
 * as the old build's did. Open notes first, newest first.
 *
 * With VITE_FEATURE_TODO_NOTES=on the panel reads the user's own notes from the API instead
 * (shri-health/todoNotes.ts, D128): open notes soonest due first, + to add one (with the D126 mic),
 * a tick to mark one done, no Delete (the contract has none). A 403 hides the panel.
 */

import { Check, Mic, Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { formatDateTime, formatTime } from '@/data/format'
import { UNATTACHED, useClinical, type VoiceNote } from '@/store/clinical'
import { useUI } from '@/store/ui'

import type { TodoNote } from '../../../../src/api/generated/model'
import { hasPermission } from '../../../shri-health/opd'
import { addTodoNote, dueText, setTodoNoteDone, todoNotesOn, updatedText, useTodoNotes } from '../../../shri-health/todoNotes'

import { cn } from '../lib/cn'
import { useShri } from '../state/store'
import { Card, Icon, PillTag, RoundButton } from '../ui/primitives'
import { VoiceField } from '../ui/VoiceField'

import { useMyDay } from './useMyDay'

const preview = (body: string) => (body.length > 60 ? `${body.slice(0, 60).trimEnd()}…` : body)

// ported from src/components/myday.tsx:581-585 (`savedAt`): a note is stamped
// with the device's clock when it is saved, so "today" is the device's today.
function savedAt(iso: string): string {
  const at = new Date(iso)
  const today = new Date()
  return at.toDateString() === today.toDateString() ? `Saved ${formatTime(at)}` : `Saved ${formatDateTime(at)}`
}

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

export function TodoNotes({ className }: { className?: string }) {
  return todoNotesOn() ? <ServerTodoNotes className={className} /> : <LocalTodoNotes className={className} />
}

function LocalTodoNotes({ className }: { className?: string }) {
  const { todos } = useMyDay()
  const toggleDone = useClinical((s) => s.toggleVoiceNoteDone)
  const remove = useClinical((s) => s.deleteVoiceNote)
  const toast = useUI((s) => s.toast)
  const openNoteModal = useShri((s) => s.openNoteModal)

  const byNewest = (a: VoiceNote, b: VoiceNote) => b.at.localeCompare(a.at)
  const open = todos.filter((t) => !t.done).sort(byNewest)
  const done = todos.filter((t) => t.done).sort(byNewest)
  const ordered = [...open, ...done]

  function deleteNote(n: VoiceNote) {
    remove(UNATTACHED, n.id)
    toast({ tone: 'info', title: 'To-do note deleted', detail: `“${preview(n.body)}”` })
  }

  return (
    <Card className={cn('pb-[80px]', className)} aria-labelledby="sh-todo-title">
      <header className="mb-[14px] flex min-h-[34px] items-center gap-[10px]">
        <h2 id="sh-todo-title" className="text-[19px]/[1.2] font-medium tracking-[-0.012em] text-sh-text">
          To-do
        </h2>
        {open.length > 0 ? (
          <span className="inline-flex h-[22px] min-w-[22px] items-center justify-center rounded-full bg-sh-control px-[7px] text-[12px] font-semibold tabular-nums text-sh-text">
            {open.length}
          </span>
        ) : (
          todos.length > 0 && (
            <PillTag tone="norm" size="xs" icon={Check} className="font-medium">
              All done
            </PillTag>
          )
        )}
        <div className="ml-auto flex items-center gap-[6px]">
          <RoundButton icon={Mic} size={40} variant="accent" label="Dictate a to-do note" onClick={() => openNoteModal({ kind: 'todo', listening: true })} />
          <RoundButton icon={Plus} size={40} variant="primary" label="Type a to-do note" strokeWidth={2.2} onClick={() => openNoteModal({ kind: 'todo', listening: false })} />
        </div>
      </header>

      {/* With the API there is no server-side store for to-dos yet: they stay in this browser (demo, synthetic data only). */}
      {REAL_API && <p className="-mt-[6px] mb-[10px] text-[12px] text-sh-text-3">Kept in this browser only.</p>}
      {ordered.length === 0 ? (
        <p className="text-[14px] text-sh-text-2">Nothing noted for today yet. Use the mic, or + to type.</p>
      ) : (
        <ul aria-label="To-do notes" className="sh-scrollbar -mx-[4px] flex min-h-0 flex-1 flex-col gap-[6px] overflow-y-auto px-[4px]">
          {ordered.map((t) => (
            <TodoRow key={t.id} body={t.body} done={t.done === true} stamp={savedAt(t.at)} onToggle={() => toggleDone(UNATTACHED, t.id)} onDelete={() => deleteNote(t)} />
          ))}
        </ul>
      )}
    </Card>
  )
}

/** The user's own notes from the API: open notes soonest due first, done ones below. + adds one
 *  (typed, or dictated with the D126 mic); the tick marks it done. A role without the
 *  permission sees no + and no tick. */
function ServerTodoNotes({ className }: { className?: string }) {
  const { state, reload, put } = useTodoNotes()
  const [adding, setAdding] = useState(false)
  const [said, setSaid] = useState('')
  const addSlot = useRef<HTMLSpanElement>(null)
  const refocus = useRef(false)
  // Back to + once the row is gone, so keyboard users keep their place.
  useEffect(() => {
    if (adding || !refocus.current) return
    refocus.current = false
    addSlot.current?.querySelector('button')?.focus()
  }, [adding])
  if (state.kind === 'forbidden') return null
  const notes = state.kind === 'ok' ? state.notes : []
  const open = notes.filter((n) => !n.done)
  const canAdd = state.kind === 'ok' && hasPermission('todo-notes:create')
  const canTick = hasPermission('todo-notes:update')

  function closeAdd() {
    refocus.current = true
    setAdding(false)
  }

  async function toggle(n: TodoNote) {
    const saved = await setTodoNoteDone(n, !n.done)
    if (!saved) return setSaid('Couldn’t change the to-do. Try again.')
    put(saved)
    setSaid(saved.done ? 'Marked done.' : 'Marked not done.')
  }

  let body: ReactNode
  if (state.kind === 'loading')
    body = (
      <p role="status" className="text-[14px] text-sh-text-2">
        Loading your to-do notes…
      </p>
    )
  else if (state.kind === 'error')
    body = (
      <div role="alert" className="flex flex-wrap items-center gap-x-[10px] text-[14px] text-sh-text-2">
        <span>Couldn’t load your to-do notes.</span>
        <button type="button" onClick={() => reload()} className="inline-flex min-h-[44px] items-center font-semibold text-sh-text hover:underline">
          Try again
        </button>
      </div>
    )
  else if (notes.length === 0)
    body = adding ? null : <p className="text-[14px] text-sh-text-2">{canAdd ? 'No open to-do notes. Use + to add one.' : 'No open to-do notes.'}</p>
  else
    body = (
      <>
        <ul aria-label="To-do notes" className="sh-scrollbar -mx-[4px] flex min-h-0 flex-1 flex-col gap-[6px] overflow-y-auto px-[4px]">
          {notes.map((n) => (
            <TodoRow
              key={n.id}
              body={n.text}
              done={n.done}
              stamp={[dueText(n), updatedText(n)].filter(Boolean).join(' · ')}
              onToggle={canTick ? () => void toggle(n) : undefined}
            />
          ))}
        </ul>
        {state.kind === 'ok' && state.more && <p className="mt-[8px] text-[12px] text-sh-text-3">Showing your first 50 open notes.</p>}
      </>
    )

  return (
    <Card className={cn('pb-[24px]', className)} aria-labelledby="sh-todo-title">
      <header className="mb-[14px] flex min-h-[34px] items-center gap-[10px]">
        <h2 id="sh-todo-title" className="text-[19px]/[1.2] font-medium tracking-[-0.012em] text-sh-text">
          To-do
        </h2>
        {open.length > 0 && (
          <span className="inline-flex h-[22px] min-w-[22px] items-center justify-center rounded-full bg-sh-control px-[7px] text-[12px] font-semibold tabular-nums text-sh-text">
            {open.length}
          </span>
        )}
        <span ref={addSlot} className="ml-auto">
          {canAdd && !adding && (
            <RoundButton
              icon={Plus}
              size={40}
              variant="primary"
              label="Add to-do"
              strokeWidth={2.2}
              onClick={() => {
                setSaid('')
                setAdding(true)
              }}
            />
          )}
        </span>
      </header>
      {adding && (
        <AddTodoRow
          onCancel={closeAdd}
          onSaved={(note) => {
            put(note)
            setSaid('To-do added.')
            closeAdd()
          }}
          onFailed={() => setSaid('Couldn’t save the to-do. Try again.')}
        />
      )}
      {body}
      <p aria-live="polite" className="sr-only">
        {said}
      </p>
    </Card>
  )
}

/** The inline add row: the words (typed, or dictated with the D126 mic beside the box), Save and
 *  Cancel. Enter saves, Escape cancels; empty words are not saved. No audio is kept. */
function AddTodoRow({ onCancel, onSaved, onFailed }: { onCancel: () => void; onSaved: (note: TodoNote) => void; onFailed: () => void }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [empty, setEmpty] = useState(false)

  async function save() {
    if (busy) return
    if (!text.trim()) return setEmpty(true)
    setBusy(true)
    const saved = await addTodoNote(text)
    setBusy(false)
    if (saved) onSaved(saved)
    else onFailed()
  }

  return (
    <form
      aria-label="Add a to-do"
      className="mb-[10px] flex flex-wrap items-center gap-[8px] rounded-[14px] bg-sh-inner p-[8px]"
      onSubmit={(ev) => {
        ev.preventDefault()
        void save()
      }}
      onKeyDown={(ev) => {
        if (ev.key === 'Escape') {
          ev.preventDefault()
          onCancel()
        }
      }}
    >
      <VoiceField
        id="sh-todo-new"
        label="To-do"
        mic="flag"
        singleLine
        className="min-w-0 flex-1 basis-[220px]"
        value={text}
        onChange={(v) => {
          setText(v)
          setEmpty(false)
        }}
        box={
          <input
            id="sh-todo-new"
            aria-label="New to-do"
            aria-invalid={empty || undefined}
            aria-describedby={empty ? 'sh-todo-new-empty' : undefined}
            autoFocus
            maxLength={500}
            value={text}
            onChange={(ev) => {
              setText(ev.target.value)
              setEmpty(false)
            }}
            placeholder="What do you need to do?"
            className="h-[44px] w-full min-w-0 rounded-[12px] bg-sh-card px-[12px] text-[14px] text-sh-text placeholder:text-sh-text-3"
          />
        }
      />
      <div className="flex items-center gap-[6px]">
        <button type="submit" disabled={busy} className="inline-flex min-h-[44px] items-center rounded-full bg-sh-accent px-[16px] text-[14px] font-semibold text-sh-accent-ink disabled:opacity-60">
          {busy ? 'Saving…' : 'Save'}
        </button>
        <button type="button" onClick={onCancel} className="inline-flex min-h-[44px] items-center rounded-full px-[12px] text-[14px] font-semibold text-sh-text-2 hover:text-sh-text">
          Cancel
        </button>
      </div>
      {empty && (
        <p id="sh-todo-new-empty" role="alert" className="w-full text-[13px] text-sh-text-2">
          Type or dictate the to-do first.
        </p>
      )}
    </form>
  )
}

/** One to-do: a tick, the words (three lines, more on tap), its time line, and a way to delete it.
 *  Without onToggle the tick is a plain marker; without onDelete there is no Delete. */
function TodoRow({ body, done, stamp, onToggle, onDelete }: { body: string; done: boolean; stamp: string; onToggle?: () => void; onDelete?: () => void }) {
  const [expanded, setExpanded] = useState(false)
  const [clamped, setClamped] = useState(false)
  const textRef = useRef<HTMLSpanElement>(null)
  const expandedRef = useRef(expanded)
  // The old row's accessible name: the words, one line, 48 characters.
  const name = body.replace(/\s+/g, ' ').slice(0, 48)

  // Whether three lines hide anything — measured, so a short note never offers "Show more".
  useEffect(() => {
    expandedRef.current = expanded
    const el = textRef.current
    if (!el) return
    const measure = () => {
      if (!expandedRef.current) setClamped(el.scrollHeight > el.clientHeight + 1)
    }
    // Measured now as well: the clamped box keeps its height, so a later reflow of the words
    // alone may never reach the observer.
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [body, expanded])

  return (
    <li className={cn('flex items-start gap-[2px] rounded-[14px] py-[3px] pr-[4px]', !done && 'bg-sh-inner')}>
      {onToggle ? (
        <button
          type="button"
          role="checkbox"
          aria-checked={done}
          aria-label={done ? `Mark as not done: ${name}` : `Mark as done: ${name}`}
          onClick={onToggle}
          className="inline-flex size-[44px] shrink-0 items-center justify-center rounded-full"
        >
          <span
            className={cn(
              'inline-flex size-[22px] items-center justify-center rounded-[7px] transition-colors duration-150',
              done ? 'bg-sh-accent text-sh-accent-ink' : 'border-2 border-(--todo-box-border) bg-white shdark:bg-sh-card',
            )}
            aria-hidden="true"
          >
            {done && <Icon icon={Check} size={14} strokeWidth={3} />}
          </span>
        </button>
      ) : (
        <span className="inline-flex size-[44px] shrink-0 items-center justify-center" aria-hidden="true">
          <span className="size-[8px] rounded-full bg-sh-accent" />
        </span>
      )}
      <span className="min-w-0 flex-1 pb-[7px] pt-[11px]">
        <span
          ref={textRef}
          className={cn('whitespace-pre-line break-words text-[14px]/[20px]', expanded ? 'block' : 'sh-clamp-3', done ? 'text-sh-muted line-through' : 'text-sh-text')}
        >
          {body}
        </span>
        <span className="mt-[2px] flex flex-wrap items-center gap-x-[6px] text-[11px]/[14px] text-sh-muted">
          <span className="tabular-nums">{stamp}</span>
          {done && (
            <>
              <span aria-hidden="true">·</span>
              <span>Done</span>
            </>
          )}
          {(clamped || expanded) && (
            <>
              <span aria-hidden="true">·</span>
              <button
                type="button"
                aria-expanded={expanded}
                onClick={() => setExpanded((v) => !v)}
                className="inline-flex min-h-[32px] items-center font-semibold text-sh-text-2 hover:text-sh-text hover:underline"
              >
                {expanded ? 'Show less' : 'Show more'}
              </button>
            </>
          )}
        </span>
      </span>
      {onDelete && (
        <RoundButton
          icon={Trash2}
          size={36}
          iconSize={16}
          variant="ghost"
          label="Delete this to-do note"
          className="mt-[4px] text-sh-muted hover:text-sh-crit-fg"
          onClick={onDelete}
        />
      )}
    </li>
  )
}
