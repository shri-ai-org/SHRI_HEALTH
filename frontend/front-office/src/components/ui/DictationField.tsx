// SHRI_HEALTH: the front office's dictation field (D126 voice input), for any free-text box: a text
// area with a mic button that writes what is said into the box, after what is already there.
// Adapted from the doctors' portal's dictation hook (doctors-portal/src/shri/logic/dictation.ts),
// copied rather than imported, since that hook depends on the portal's own stores; the two could
// later be extracted into one shared package. It uses the browser's own speech recognition, which
// sends the audio to the browser maker's service (Google, in Chrome), as the notes' dictation does.
// Nothing heard is stored: the words go only into the box. The mic shows only with
// VITE_FEATURE_DICTATION_FIELDS on and a browser that can listen.
import { Mic, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { cn } from '../../utils/cn'
import { errorClass, hintClass, inputClass, labelClass } from '../../utils/formClasses'

interface RecognitionResult {
  isFinal: boolean
  0: { transcript: string }
}
interface Recognition {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: { resultIndex: number; results: ArrayLike<RecognitionResult> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}
type RecognitionCtor = new () => Recognition

/** The browser's recognizer, or undefined where it cannot listen (Firefox, insecure pages, tests). */
function recognizer(): RecognitionCtor | undefined {
  if (typeof window === 'undefined' || !window.isSecureContext) return undefined
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition
}

/** The feature switch for voice input in free-text boxes (D126); off by default. */
export function dictationEnabled(): boolean {
  return import.meta.env.VITE_FEATURE_DICTATION_FIELDS === 'on'
}

/** What a recognizer error means for the person, in words they can act on; null when it needs no message. */
export function dictationNotice(error: string): string | null {
  if (error === 'no-speech' || error === 'aborted') return null
  if (error === 'not-allowed' || error === 'service-not-allowed') return 'The microphone is blocked for this site. Allow it in the browser, or type instead.'
  if (error === 'audio-capture') return 'No microphone was found. Type instead.'
  if (error === 'network') return 'Voice input needs a connection to the speech service. Type instead.'
  return 'Voice input stopped. Press the mic to try again, or type instead.'
}

/** Joins a new take to the text already in the box with one space, never two. */
export function appendSpeech(current: string, heard: string): string {
  const words = heard.trim()
  if (!words) return current
  return current.trim() ? `${current.replace(/\s+$/, '')} ${words}` : words
}

export function DictationField({
  id,
  name,
  label,
  required,
  error,
  hint,
  value,
  onChange,
  maxLength = 500,
}: {
  id: string
  name?: string
  label: string
  required?: boolean
  error?: string
  hint?: string
  value: string
  onChange: (value: string) => void
  maxLength?: number
}) {
  const Ctor = recognizer()
  const canListen = dictationEnabled() && Ctor !== undefined
  const [listening, setListening] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const recognition = useRef<Recognition | null>(null)
  // The take keeps running across the browser's own pauses until Stop (as the notes' mic does).
  const wanted = useRef(false)
  const latest = useRef(value)
  useEffect(() => {
    latest.current = value
  }, [value])

  useEffect(
    () => () => {
      wanted.current = false
      recognition.current?.abort()
    },
    [],
  )

  function start() {
    if (!Ctor) return
    const rec = new Ctor()
    rec.lang = 'en-US'
    rec.continuous = true
    rec.interimResults = false
    rec.onresult = (event) => {
      let heard = ''
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i]!
        if (result.isFinal) heard += ` ${result[0].transcript}`
      }
      const next = appendSpeech(latest.current, heard).slice(0, maxLength)
      if (next !== latest.current) {
        latest.current = next
        onChange(next)
      }
    }
    rec.onerror = (event) => {
      const message = dictationNotice(event.error)
      if (message) {
        wanted.current = false
        setNotice(message)
      }
    }
    rec.onend = () => {
      if (wanted.current) {
        rec.start()
        return
      }
      recognition.current = null
      setListening(false)
    }
    recognition.current = rec
    wanted.current = true
    setNotice(null)
    setListening(true)
    rec.start()
  }

  function stop() {
    wanted.current = false
    recognition.current?.stop()
  }

  const describedBy = [hint ? `${id}-hint` : null, error ? `${id}-error` : null, notice ? `${id}-notice` : null].filter(Boolean).join(' ') || undefined

  return (
    <div>
      <label htmlFor={id} className={labelClass}>
        {label}
        {required ? <span className="text-critical-fg"> *</span> : null}
      </label>
      {hint ? (
        <p id={`${id}-hint`} className={hintClass}>
          {hint}
        </p>
      ) : null}
      <div className="relative">
        <textarea
          id={id}
          name={name}
          value={value}
          rows={3}
          maxLength={maxLength}
          required={required}
          onChange={(event) => onChange(event.target.value)}
          aria-invalid={Boolean(error)}
          aria-describedby={describedBy}
          className={cn(inputClass, 'py-2.5', canListen && 'pr-12', error && errorClass)}
        />
        {canListen ? (
          <button
            type="button"
            onClick={listening ? stop : start}
            aria-pressed={listening}
            aria-label={listening ? `Stop dictating into ${label}` : `Dictate into ${label}`}
            className={cn(
              'focus-ring absolute right-2 top-2 inline-flex h-9 w-9 items-center justify-center rounded-full transition-colors',
              listening ? 'bg-critical-fg text-white' : 'bg-surface-2 text-ink-muted hover:text-ink',
            )}
          >
            {listening ? <Square aria-hidden="true" className="h-4 w-4" /> : <Mic aria-hidden="true" className="h-4 w-4" />}
          </button>
        ) : null}
      </div>
      {listening ? (
        <p className="mt-1 text-xs text-ink-muted" role="status">
          Listening… press stop when you're done.
        </p>
      ) : null}
      {notice ? (
        <p id={`${id}-notice`} className="mt-1 text-xs text-ink-muted" role="status">
          {notice}
        </p>
      ) : null}
      {error ? (
        <p id={`${id}-error`} className="mt-1 text-xs text-critical-fg">
          {error}
        </p>
      ) : null}
    </div>
  )
}
