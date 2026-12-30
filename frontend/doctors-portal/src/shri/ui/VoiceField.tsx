/**
 * VoiceField — a text box that is typed into always and spoken into on one
 * press, in this build's look, with the old build's behaviour
 * (`src/components/voicefield.tsx`; as `layout="note"`, the box of its My Day
 * `DictationPanel`, `src/components/dictation.tsx:644-906`).
 *
 *   · The box opens empty. Nothing is pre-filled, ever.
 *   · It is a chat bar: always typable, the microphone inside it. Pressing the
 *     mic raises the browser's own permission prompt and listens; the words
 *     are written INTO THE BOX as they are spoken, after whatever was already
 *     there, which is kept. Stop ends it; the text is then plain text again.
 *   · One microphone at a time (`useVoiceArbiter`): while another box listens,
 *     this one's mic says so.
 *   · Under dictated text sits one quiet provenance line: ◆ dictated · live ·
 *     confidence · Why?.
 *   · Where the browser cannot listen, the box says why in one line and stays
 *     typeable. There is no canned text standing in for speech.
 *
 * The two layouts keep the two old rules that differ:
 *   field — a form's free text. The mic is an AI-101 affordance, so with AI
 *           off it is HIDDEN, not greyed; AI-104 offers to tidy the text, with
 *           Undo; a new take joins the old text as a new sentence.
 *   note  — the My Day note. Its mic stays with AI off (the old panel's), it is
 *           absent where the browser cannot listen at all, and it offers no
 *           tidy-up; a new take continues the text.
 *
 * `typeAlong` (the video visit's notes): the box stays typeable while the mic
 * listens. The words still being heard show faintly under it, and each phrase
 * joins the end of the text once it is settled — so the doctor's own typing is
 * never written over.
 *
 * `mic` (D126) says which rule shows the mic:
 *   ai   — the default, as above: a form's mic shows with the clinic's AI on.
 *   flag — a field that gained its mic for D126. It shows only in a build with
 *          VITE_FEATURE_DICTATION_FIELDS=on (demo and development, until Q37);
 *          without it the field is exactly what it was (`box` as given, or
 *          the box without a mic). With it, the words go in AT THE CURSOR,
 *          the take stops when focus leaves the field, "no speech" is said,
 *          and a screen reader hears when it listens and when words land.
 *          `box` keeps a screen's own input or textarea (a single line or
 *          many) and its look; the mic sits beside it.
 *   none — never a mic (D126: no mic on any prescription field).
 * Nothing is stored or sent by the box itself: the words go only into the field.
 */

import { Loader, Mic, MicOff, PenLine, Square } from 'lucide-react'
import {
  cloneElement,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type FocusEvent,
  type InputHTMLAttributes,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
  type SyntheticEvent,
  type Ref,
  type TextareaHTMLAttributes,
} from 'react'

import type { ConfidenceBand } from '@/atlas/confidence'
import { tidyText } from '@/data/abbreviations'
import { formatClock } from '@/data/format'
import { LANGUAGES } from '@/data/kit'
import { joinSpeech } from '@/data/scribe'
import { useAI } from '@/store/ai'
import { useCurrentStaff, useSession } from '@/store/session'
import { useUI } from '@/store/ui'

import { cn } from '../lib/cn'
import { STREAM_MODEL } from '../logic/asrStream'
import { dictationWhy, useVoiceArbiter, type DictationPhase, type DictationRun, type DictationState } from '../logic/dictation'
import { dictationFieldsOn, insertSpoken } from '../logic/dictationFields'
import { useVoiceEngine } from '../logic/voiceEngine'
import { useAiActive } from '../state/ai'

import { TextArea, TextInput } from './forms'
import { useTypewriter } from '../logic/typewriter'
import { ConfidenceMark, Diamond, Icon, Pill, RoundButton } from './primitives'

export interface DictatedMeta {
  /** The box's value after the words landed. */
  text: string
  model: string
  band: ConfidenceBand
  confidence: number
  /** False where the recogniser gave no score — show the band, not a percentage. */
  scored: boolean
  words: number
}

/** What an owner can do to the box it holds — Save stops a take in progress first. */
export interface VoiceFieldHandle {
  stop: () => void
}

/** A form's new take starts a new sentence (`voicefield.tsx` `append`). */
function asSentence(existing: string, spoken: string): string {
  const a = existing.trim()
  const b = spoken.trim()
  if (!a) return b
  if (!b) return a
  return `${a}${/[.!?]$/.test(a) ? '' : '.'} ${b}`
}

/** A screen's own box that a D126 mic sits beside (`mic="flag"`). */
type OwnBox = ReactElement<(InputHTMLAttributes<HTMLInputElement> | TextareaHTMLAttributes<HTMLTextAreaElement>) & { ref?: Ref<HTMLInputElement | HTMLTextAreaElement> }>

/** Said in the field when a take ends with nothing heard. */
export const NO_SPEECH = 'No speech was heard. Press the microphone and speak, or type instead.'

type VoiceFieldProps = Parameters<typeof VoiceFieldBody>[0]

export function VoiceField(props: VoiceFieldProps) {
  // D126: without the flag, a field that gained its mic for D126 is exactly what it was.
  if (props.mic === 'flag' && !dictationFieldsOn()) return props.box ?? <VoiceFieldBody {...props} mic="none" />
  return <VoiceFieldBody {...props} />
}

function VoiceFieldBody({
  id,
  label,
  layout = 'field',
  typeAlong = false,
  required,
  value,
  onChange,
  onDictated,
  rows = 5,
  placeholder,
  typedPlaceholder,
  disabled,
  hint,
  autoStart,
  autoFocus,
  onPhase,
  onBlur,
  className,
  boxClassName,
  labelExtra,
  tidy = true,
  handle,
  mic = 'ai',
  box,
  singleLine = false,
  maxLength,
}: {
  id: string
  /** The field's name — its visible label, or (layout `note`) the box's accessible name. */
  label: string
  layout?: 'field' | 'note'
  /** Typeable while listening; settled phrases join the end of the text, the rest shows under the box. */
  typeAlong?: boolean
  required?: boolean
  value: string
  /** Every change; `source` is `'dictation'` while words are being written in from the microphone. */
  onChange: (v: string, source?: 'dictation') => void
  /** Once per recording, on Stop, after the words have landed in the box. */
  onDictated?: (meta: DictatedMeta) => void
  rows?: number
  placeholder?: string
  /** The placeholder when there is no microphone to press. */
  typedPlaceholder?: string
  disabled?: boolean
  hint?: ReactNode
  /** Opened from a microphone: already listening. */
  autoStart?: boolean
  /** Opened to be typed into: the box takes focus. */
  autoFocus?: boolean
  /** Told whenever the take's phase changes — an owner's Save waits while the permission prompt is up. */
  onPhase?: (phase: DictationPhase) => void
  /** Leaving the field — where a form checks what was written (validation on blur, never on keystroke). */
  onBlur?: () => void
  className?: string
  boxClassName?: string
  labelExtra?: ReactNode
  /** AI-104 tidy-up under a field with text (layout `field` only). */
  tidy?: boolean
  handle?: Ref<VoiceFieldHandle>
  /** Which rule shows the mic (D126; see the top of this file). */
  mic?: 'ai' | 'flag' | 'none'
  /** `mic="flag"`: the screen's own input or textarea, kept as it is; its label stays the screen's (`label` names the mic). */
  box?: OwnBox
  /** One line (an input) instead of a textarea, for the box drawn here. */
  singleLine?: boolean
  /** The most characters the field holds; spoken words past it are left out, and the field says so. */
  maxLength?: number
}) {
  const note = layout === 'note'
  /** A field that gained its mic for D126 (the flag is on, or `VoiceField` would not have drawn this). */
  const d126 = mic === 'flag'
  const aiActive = useAiActive()
  const recordDisposition = useAI((s) => s.record)
  const openExplain = useUI((s) => s.openExplain)
  const me = useCurrentStaff()
  const language = useSession((s) => s.language)
  const activeId = useVoiceArbiter((s) => s.activeId)

  /** What was in the box when recording started. Non-null exactly while a take is open. */
  const base = useRef<string | null>(null)
  const valueRef = useRef(value)
  const boxRef = useRef<HTMLTextAreaElement | HTMLInputElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  /** D126: where the cursor was in the box (the last selection seen), and where this take's words go. */
  const caret = useRef<number | null>(null)
  const insertAt = useRef(0)
  /** D126: "no speech" or "didn't fit", said under the box until the next take or keystroke. */
  const [fieldNotice, setFieldNotice] = useState<string | null>(null)
  /** D126: what a screen reader hears — listening, and words landing. */
  const [announce, setAnnounce] = useState('')
  const max = maxLength ?? box?.props.maxLength
  const [dictatedMeta, setDictatedMeta] = useState<DictatedMeta | null>(null)
  /** The doctor's own change since the last take landed. */
  const [edited, setEdited] = useState(false)
  /** What the text was before Tidy up, so Undo is exact. */
  const [beforeTidy, setBeforeTidy] = useState<{ was: string; changes: string[] } | null>(null)
  const join = note ? joinSpeech : asSentence

  /** typeAlong: how much of this take's settled words is already in the box. */
  const fed = useRef('')

  /** The take closes exactly once: the final words land, and `onDictated` hears about it. */
  function land(run: DictationRun) {
    const was = base.current
    base.current = null
    if (was === null) return
    if (d126) {
      // D126: the words go in at the cursor, as plain editable text; the doctor reviews them.
      const spoken = run.text.trim()
      const put = insertSpoken(was, insertAt.current, spoken, max)
      if (put.text !== was) {
        onChange(put.text, 'dictation')
        const meta: DictatedMeta = { text: put.text, model: run.model, band: run.band, confidence: run.confidence, scored: run.scored, words: spoken.split(/\s+/).length }
        setDictatedMeta(meta)
        onDictated?.(meta)
        setAnnounce(`Dictation added to ${label.toLowerCase()}. Review it before you save.`)
      } else if (valueRef.current !== was) {
        onChange(was)
      }
      if (put.clipped) setFieldNotice(`Some words didn’t fit: this field holds up to ${max!.toLocaleString('en-US')} characters.`)
      else if (spoken === '' && !run.notice) setFieldNotice(NO_SPEECH)
      if (spoken === '') setAnnounce('')
      caret.current = put.end
      window.setTimeout(() => {
        const el = boxRef.current
        if (!el || !wrapRef.current?.contains(document.activeElement ?? null)) return
        el.focus()
        el.setSelectionRange(put.end, put.end)
      }, 0)
      return
    }
    if (typeAlong) {
      // What the doctor typed stays; only the words not yet in the box join its end.
      const spoken = run.text.trim()
      const rest = spoken.startsWith(fed.current) ? spoken.slice(fed.current.length).trim() : fed.current ? '' : spoken
      fed.current = ''
      const text = rest ? join(valueRef.current, rest) : valueRef.current
      if (rest) onChange(text, 'dictation')
      if (spoken) {
        const meta: DictatedMeta = { text, model: run.model, band: run.band, confidence: run.confidence, scored: run.scored, words: spoken.split(/\s+/).length }
        setDictatedMeta(meta)
        onDictated?.(meta)
      }
      return
    }
    const spoken = run.text.trim()
    if (spoken !== '') {
      const text = join(was, spoken)
      onChange(text, 'dictation')
      const meta: DictatedMeta = { text, model: run.model, band: run.band, confidence: run.confidence, scored: run.scored, words: spoken.split(/\s+/).length }
      setDictatedMeta(meta)
      setEdited(false)
      onDictated?.(meta)
    } else if (valueRef.current !== was) {
      // Nothing was heard: the box goes back to exactly what it held.
      onChange(was)
    }
    window.setTimeout(() => boxRef.current?.focus(), 0)
  }

  const d = useVoiceEngine({ arbiterId: id, onEnd: land })
  /** Shri Health's own speech service: Tamil and English in, English out — and, by the brief, no AI labels on it. */
  const streaming = d.engine === 'stream'
  useImperativeHandle(handle, () => ({ stop: d.stop }), [d.stop])

  useEffect(() => {
    valueRef.current = value
  })

  const recording = d.phase === 'recording'
  const requesting = d.phase === 'requesting'
  /** After Stop, while the service settles the last words — the box waits for them. */
  const processing = d.phase === 'processing'
  const listening = recording || requesting || processing
  const onPhaseRef = useRef(onPhase)
  onPhaseRef.current = onPhase
  useEffect(() => onPhaseRef.current?.(d.phase), [d.phase])

  /** The words go INTO the box as they are spoken, after what was already there — typed in, from the service. */
  const liveSpoken = recording || processing ? joinSpeech(d.settled, d.interim) : ''
  const typed = useTypewriter(liveSpoken, streaming)
  // typeAlong: each settled phrase joins the end of whatever the box holds now.
  useEffect(() => {
    if (!typeAlong || !(recording || processing) || base.current === null) return
    const now = d.settled.trim()
    if (now.length <= fed.current.length || !now.startsWith(fed.current)) return
    const add = now.slice(fed.current.length).trim()
    fed.current = now
    if (add) onChange(join(valueRef.current, add), 'dictation')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typeAlong, recording, processing, d.settled])
  useEffect(() => {
    if (typeAlong || !(recording || processing) || base.current === null || typed === '') return
    const next = d126 ? insertSpoken(base.current, insertAt.current, typed, max).text : join(base.current, typed)
    if (next !== valueRef.current) onChange(next, 'dictation')
    // `onChange` and `join` are stable in meaning; the words are what drive this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recording, processing, typed])

  function start() {
    base.current = value
    fed.current = ''
    setBeforeTidy(null)
    if (d126) {
      insertAt.current = Math.min(caret.current ?? value.length, value.length)
      setFieldNotice(null)
      setAnnounce('')
      // Focus stays in the field while it listens (some browsers do not focus a pressed button), so leaving it stops the take.
      boxRef.current?.focus({ preventScroll: true })
    }
    d.start()
  }

  // D126: a screen reader hears when the field starts listening.
  useEffect(() => {
    if (d126 && recording) setAnnounce(`Listening for ${label.toLowerCase()}. Press Stop or Escape when you’re done.`)
  }, [d126, recording, label])

  /** D126: the take stops when focus leaves the field — but not for the browser's own permission prompt, which takes the window's focus. */
  function leave(e: FocusEvent<HTMLDivElement>) {
    onBlur?.()
    if (!d126 || !listening) return
    const next = e.relatedTarget as Node | null
    if (next && e.currentTarget.contains(next)) return
    window.setTimeout(() => {
      if (document.hasFocus() && !wrapRef.current?.contains(document.activeElement)) d.stop()
    }, 0)
  }

  /** D126: Escape stops a take, as the Stop button does. */
  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    if (!d126 || !listening || e.key !== 'Escape') return
    e.preventDefault()
    e.stopPropagation()
    d.stop()
  }

  // Opened from a microphone, it is already listening; opened from a plus, the box is ready to type.
  const startRef = useRef(start)
  startRef.current = start
  useEffect(() => {
    if (autoStart && d.supportNotice === null) startRef.current()
    else if (autoFocus) window.setTimeout(() => boxRef.current?.focus(), 0)
    // Once, on open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // A form's mic is an AI-101 affordance: absent with AI off. The note's is absent only where the browser cannot listen.
  // A D126 field's mic shows with the flag (it says why if the browser cannot listen); `none` never has one.
  const hasMic = !disabled && mic !== 'none' && (d126 || (note ? d.supportNotice === null : aiActive))
  const someoneElse = activeId !== null && activeId !== id
  const hasText = value.trim() !== ''
  const tidied = useMemo(() => tidyText(value), [value])
  // A D126 field gains a mic and nothing else: no tidy-up.
  const canTidy = !note && !d126 && tidy && aiActive && !disabled && !listening && hasText && tidied.text !== value
  const notice = note ? (d.notice ?? d.supportNotice) : d.notice
  const micLabel = note ? (dictatedMeta ? 'Dictate more' : 'Dictate') : `Dictate into ${/^[A-Z][a-z]/.test(label) ? label.charAt(0).toLowerCase() + label.slice(1) : label}`
  /** D126: where the cursor is, so the next take's words go there. */
  const track = (el: HTMLInputElement | HTMLTextAreaElement) => {
    if (d126) caret.current = el.selectionStart
  }
  /** A single line: the screen's own input, or `singleLine`. */
  const oneLine = box ? box.type === 'input' : singleLine
  const langLabel = LANGUAGES.find((l) => l.code === language)?.label

  const why = (meta: DictatedMeta) =>
    openExplain(
      dictationWhy({
        touchpointId: `dictation-${id}`,
        model: meta.model,
        band: meta.band,
        confidence: meta.confidence,
        language,
        commits: note ? 'save' : 'sign',
      }),
    )

  const ownBox = box
    ? cloneElement(box, {
        ref: (el: HTMLInputElement | HTMLTextAreaElement | null) => {
          boxRef.current = el
          const r = box.props.ref
          if (typeof r === 'function') r(el)
          else if (r) (r as { current: typeof el }).current = el
        },
        readOnly: box.props.readOnly || recording || processing,
        'aria-busy': recording || processing || undefined,
        onChange: (e: ChangeEvent<HTMLInputElement & HTMLTextAreaElement>) => {
          setFieldNotice(null)
          box.props.onChange?.(e)
        },
        onSelect: (e: SyntheticEvent<HTMLInputElement & HTMLTextAreaElement>) => {
          track(e.currentTarget)
          box.props.onSelect?.(e)
        },
        className: cn(box.props.className, oneLine ? 'min-w-0 flex-1' : 'pr-[52px]', (recording || processing) && 'inset-ring-2 inset-ring-sh-accent'),
      })
    : null

  const boxProps = {
    id,
    value,
    disabled,
    readOnly: !typeAlong && (recording || processing),
    'aria-busy': recording || processing,
    'aria-label': note ? label : undefined,
    'data-autofocus': autoFocus ? 'true' : undefined,
    'aria-describedby': hint ? `${id}-hint` : undefined,
    maxLength,
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      setEdited(true)
      setFieldNotice(null)
      onChange(e.target.value)
    },
    onSelect: (e: SyntheticEvent<HTMLInputElement | HTMLTextAreaElement>) => track(e.currentTarget),
    placeholder:
      recording ? 'Listening…' : processing ? 'Processing…' : hasMic ? (placeholder ?? `Type the ${label.toLowerCase()}, or press the microphone…`) : (typedPlaceholder ?? `Type the ${label.toLowerCase()}…`),
  }
  const ownClass = cn(
    hasMic && (note ? 'pb-[58px]' : oneLine ? 'pr-[56px]' : 'pr-[52px]'),
    note && 'min-h-0 resize-none rounded-[18px] border border-sh-line bg-(--note-box-bg) hover:bg-(--note-box-bg)',
    (recording || processing) && 'inset-ring-2 inset-ring-sh-accent',
    boxClassName,
  )
  const drawnBox = ownBox ?? (oneLine ? (
    <TextInput {...boxProps} ref={boxRef as Ref<HTMLInputElement>} className={ownClass} />
  ) : (
    <TextArea {...boxProps} ref={boxRef as Ref<HTMLTextAreaElement>} rows={rows} className={ownClass} />
  ))

  /** D126: one button that starts and stops, so focus stays on it through the take (and Stop-on-leave works). */
  const d126Mic = (
    <RoundButton
      icon={listening ? Square : Mic}
      size={36}
      iconSize={listening ? 14 : 16}
      variant={listening ? 'primary' : 'accent'}
      label={listening ? `Stop dictating into ${label.toLowerCase()}` : someoneElse ? 'Another field is listening' : micLabel}
      aria-label={listening ? `Stop dictating into ${label.toLowerCase()}` : micLabel}
      aria-disabled={(someoneElse && !listening) || processing || undefined}
      onClick={() => {
        if (processing || (someoneElse && !listening)) return
        if (listening) d.stop()
        else start()
      }}
      className={cn('shrink-0', ((someoneElse && !listening) || processing) && 'cursor-not-allowed opacity-50')}
    />
  )

  return (
    <div ref={wrapRef} className={cn('min-w-0', className)} onBlur={leave} onKeyDown={onKey}>
      {!note && !box && (
        <div className="mb-[6px] flex flex-wrap items-center justify-between gap-[8px]">
          <label htmlFor={id} className="flex items-center gap-[6px] text-[13px] font-medium text-sh-text-2">
            {label}
            {required && (
              <>
                <span className="text-sh-crit-fg" aria-hidden="true">
                  *
                </span>
                <span className="sr-only"> (required)</span>
              </>
            )}
            {labelExtra}
          </label>
        </div>
      )}

      {/* One box, the microphone inside it (a single line: beside it). */}
      <div className={cn('relative', note && 'flex min-h-0 flex-1 flex-col', d126 && oneLine && box && 'flex items-center gap-[6px]', d126 && !oneLine && box && 'grid')}>
        {drawnBox}
        {hasMic && d126 ? (
          box && oneLine ? (
            d126Mic
          ) : (
            <div className={cn('absolute right-[8px]', oneLine ? 'top-1/2 -translate-y-1/2' : 'bottom-[8px]')}>{d126Mic}</div>
          )
        ) : null}
        {hasMic &&
          !d126 &&
          (note ? (
            <div className="absolute bottom-[10px] left-[10px] right-[10px] flex items-center gap-[10px]">
              {processing ? (
                <Processing />
              ) : listening ? (
                <RoundButton
                  icon={Square}
                  size={44}
                  iconSize={14}
                  label="Stop recording"
                  onClick={d.stop}
                  className={cn('bg-(--stop) text-white hover:bg-(--stop) hover:brightness-95 [&_svg]:fill-current', streaming && recording && 'motion-safe:animate-[sh-mic-glow_1.8s_ease-in-out_infinite]')}
                />
              ) : (
                <RoundButton icon={Mic} size={44} iconSize={19} variant="accent" label={micLabel} onClick={start} />
              )}
              {recording && <Listening d={d} label={streaming ? 'Listening…' : 'Listening · live recognition'} plain={streaming} />}
            </div>
          ) : (
            <div className="absolute bottom-[8px] right-[8px]">
              {processing ? (
                <RoundButton icon={Loader} size={36} iconSize={14} variant="control" label="Processing…" disabled onClick={() => undefined} className="[&_svg]:animate-spin motion-reduce:[&_svg]:animate-none" />
              ) : listening ? (
                <RoundButton
                  icon={Square}
                  size={36}
                  iconSize={14}
                  variant="primary"
                  label="Stop recording"
                  onClick={d.stop}
                  className={cn(streaming && recording && 'motion-safe:animate-[sh-mic-glow_1.8s_ease-in-out_infinite]')}
                />
              ) : (
                <RoundButton
                  icon={Mic}
                  size={36}
                  iconSize={16}
                  variant="accent"
                  label={someoneElse ? 'Another field is listening' : micLabel}
                  aria-label={micLabel}
                  disabled={someoneElse}
                  onClick={start}
                />
              )}
            </div>
          ))}
      </div>

      {/* typeAlong: the words still being heard, under the box until they settle into it. */}
      {typeAlong && recording && d.interim.trim() !== '' && (
        <p className="mt-[6px] text-[13px] italic text-sh-text-3" data-hearing="">
          Hearing: “{d.interim.trim()}”
        </p>
      )}

      {/* While it listens: the permission prompt, or (in a form) the levels and the clock. */}
      {requesting && <RequestingLine className="mt-[8px]" />}
      {recording && !note && (
        <div className="mt-[8px] flex flex-wrap items-center gap-x-[10px] gap-y-[4px]">
          <Listening d={d} label={streaming ? 'Listening…' : 'Listening · live'} plain={streaming} />
        </div>
      )}
      {processing && !note && <Processing className="mt-[8px]" />}
      {recording && note && !streaming && (
        <p className="mt-[8px] truncate text-[12px] text-sh-text-3">
          {d.model} · {langLabel}
        </p>
      )}
      {d.engineNotice && !listening && <p className="mt-[8px] text-[12px] text-sh-text-3">{d.engineNotice}</p>}

      {/* Why the microphone could not be used, said plainly. The box above stays typeable. */}
      {notice && !recording && <DictationNotice className="mt-[10px]">{notice}</DictationNotice>}
      {d126 && fieldNotice && !listening && !notice && <DictationNotice className="mt-[10px]">{fieldNotice}</DictationNotice>}
      {/* D126: what a screen reader hears as the take starts and as its words land. */}
      {d126 && (
        <p role="status" className="sr-only">
          {announce}
        </p>
      )}

      {/* One quiet provenance line under dictated text (not on a D126 field: it gains a mic and nothing else). */}
      {!d126 && !listening && hasText && dictatedMeta && dictatedMeta.model === STREAM_MODEL && note && edited && (
        <p className="mt-[8px] inline-flex items-center gap-[5px] text-[12px] font-medium text-sh-norm-fg">
          <Icon icon={PenLine} size={12} />
          edited by you
        </p>
      )}
      {!d126 && !listening && hasText && dictatedMeta && dictatedMeta.model !== STREAM_MODEL && (
        <div className="mt-[8px] flex flex-wrap items-center gap-x-[10px] gap-y-[4px] text-[12px] text-sh-text-2">
          <span className="inline-flex min-w-0 items-center gap-[5px]">
            <Diamond />
            <span className="truncate">{note ? `Dictated · live · ${dictatedMeta.model}` : 'Dictated · live'}</span>
          </span>
          <ConfidenceMark band={dictatedMeta.band} />
          <button
            type="button"
            onClick={() => why(dictatedMeta)}
            className="inline-flex min-h-[32px] items-center font-semibold text-sh-text underline-offset-2 hover:underline"
          >
            Why?
          </button>
          {note && edited && (
            <span className="inline-flex items-center gap-[5px] font-medium text-sh-norm-fg">
              <Icon icon={PenLine} size={12} />
              edited by you
            </span>
          )}
        </div>
      )}

      {/* AI-104 — the same table that rejects a banned abbreviation offers to write it out. */}
      {!listening && (canTidy || beforeTidy) && (
        <div className="mt-[8px] flex flex-wrap items-center gap-x-[10px] gap-y-[4px] text-[12px]">
          {canTidy && (
            <Pill
              variant="inner"
              size="sm"
              title={tidied.changes.join(' · ')}
              onClick={() => {
                setBeforeTidy({ was: value, changes: tidied.changes })
                onChange(tidied.text)
                recordDisposition({ touchpointId: `tidy-${id}`, disposition: 'Accepted', by: me.name, modelVersion: 'AI-104 tidy v1.0', confidence: 'HIGH' })
              }}
            >
              <Diamond />
              Tidy up with AI
              <span className="text-sh-text-3">
                · {tidied.changes.length} {tidied.changes.length === 1 ? 'change' : 'changes'}
              </span>
            </Pill>
          )}
          {beforeTidy && !canTidy && (
            <>
              <span className="inline-flex items-center gap-[5px] text-sh-text-2">
                <Diamond />
                Tidied · {beforeTidy.changes.join(', ')}
              </span>
              <button
                type="button"
                onClick={() => {
                  onChange(beforeTidy.was)
                  setBeforeTidy(null)
                }}
                className="inline-flex min-h-[32px] items-center font-semibold text-sh-text-2 underline decoration-dotted underline-offset-2 hover:text-sh-text"
              >
                Undo
              </button>
            </>
          )}
        </div>
      )}

      {hint && (
        <p id={`${id}-hint`} className="mt-[6px] text-[12px]/[1.4] text-sh-text-3">
          {hint}
        </p>
      )}
    </div>
  )
}

/** The levels off the microphone, the clock, and what is listening. */
function Listening({ d, label, plain }: { d: DictationState; label: string; plain?: boolean }) {
  return (
    <>
      <span className="flex h-[18px] items-center gap-[3px]" aria-hidden="true">
        {d.bars.slice(-12).map((b, i) => (
          <span key={i} className="w-[3px] rounded-full bg-sh-accent transition-[height] duration-100" style={{ height: `${Math.max(4, Math.round(b * 18))}px` }} />
        ))}
      </span>
      <span className="text-[12px] tabular-nums text-sh-text-2">{formatClock(d.elapsedSec)}</span>
      <span className="inline-flex min-w-0 items-center gap-[5px] truncate text-[12px] text-sh-text-2">
        {!plain && <Diamond />}
        {label}
      </span>
    </>
  )
}

/** After Stop, while the last words are being turned into English. */
function Processing({ className }: { className?: string }) {
  return (
    <p role="status" className={cn('flex items-center gap-[8px] text-[13px] text-sh-text-2', className)}>
      <Icon icon={Loader} size={14} className="shrink-0 animate-spin motion-reduce:animate-none" />
      Processing…
    </p>
  )
}

/** The one line shown while the browser's own permission prompt is up. */
function RequestingLine({ className }: { className?: string }) {
  return (
    <p role="status" className={cn('flex items-center gap-[8px] text-[13px] text-sh-text-2', className)}>
      <Icon icon={Loader} size={14} className="shrink-0 animate-spin motion-reduce:animate-none" />
      Allow microphone access in your browser’s prompt…
    </p>
  )
}

/** Why recognition could not run, and what to do about it. */
function DictationNotice({ children, className }: { children: string; className?: string }) {
  return (
    <p role="status" className={cn('flex items-start gap-[8px] rounded-[14px] bg-sh-warn-bg px-[12px] py-[10px] text-[13px] text-sh-warn-fg', className)}>
      <Icon icon={MicOff} size={14} className="mt-[2px] shrink-0" />
      <span className="min-w-0 flex-1">{children}</span>
    </p>
  )
}
