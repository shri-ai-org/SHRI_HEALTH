import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { insertSpoken } from '../logic/dictationFields'
import { NOTICE } from '../logic/speech'
import { NO_SPEECH, VoiceField } from './VoiceField'

// The signed-in clinician comes from the API's session; these tests have none.
vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

// D126: a field that gains a mic for D126 (`mic="flag"`) shows it only with
// VITE_FEATURE_DICTATION_FIELDS=on; without it the screen's own box is left exactly as it was.
// The browser's recogniser is a stand-in here; nothing is heard, stored or sent.

class FakeRecognition {
  static all: FakeRecognition[] = []
  lang = ''
  continuous = false
  interimResults = false
  maxAlternatives = 1
  onresult: ((e: unknown) => void) | null = null
  onerror: ((e: { error: string }) => void) | null = null
  onend: (() => void) | null = null
  constructor() {
    FakeRecognition.all.push(this)
  }
  start() {}
  stop() {
    this.onend?.()
  }
  abort() {}
  say(transcript: string) {
    this.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript, confidence: 0.9 }], { isFinal: true })] })
  }
}
const live = () => FakeRecognition.all[FakeRecognition.all.length - 1]

beforeEach(() => {
  FakeRecognition.all = []
  vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
  Object.assign(window, { SpeechRecognition: FakeRecognition, isSecureContext: true })
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn(async () => ({ getTracks: () => [{ stop: () => undefined }] })) },
  })
})
afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
})

/** A screen's own textarea (as on the follow-up screen), with its label, and a button outside it. */
function Form({ start = '', maxLength = 500, input = false }: { start?: string; maxLength?: number; input?: boolean }) {
  const [note, setNote] = useState(start)
  const box = input ? (
    <input id="fu-note" maxLength={maxLength} value={note} onChange={(e) => setNote(e.target.value)} className="rounded border px-2 py-1" />
  ) : (
    <textarea id="fu-note" maxLength={maxLength} value={note} onChange={(e) => setNote(e.target.value)} className="rounded border px-2 py-1" rows={2} />
  )
  return (
    <form aria-label="Follow-up">
      <label htmlFor="fu-note">Note for the front desk (optional)</label>
      <VoiceField id="fu-note" label="Note for the front desk" mic="flag" value={note} onChange={setNote} box={box} />
      <button type="button">Elsewhere</button>
    </form>
  )
}

const box = () => screen.getByLabelText('Note for the front desk (optional)') as HTMLTextAreaElement

async function pressMic() {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Dictate into note for the front desk' }))
    await Promise.resolve()
  })
}
async function pressStop() {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Stop dictating into note for the front desk' }))
    await new Promise((r) => setTimeout(r, 0))
  })
}

describe('D126 dictation field, flag off', () => {
  it('leaves the screen’s own box exactly as it was, with no mic', () => {
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', '')
    const { container } = render(<Form start="Call Monday" />)
    expect(screen.queryByRole('button', { name: /dictat/i })).toBeNull()
    expect(container.querySelector('form > textarea#fu-note')).not.toBeNull()
    expect(box().className).toBe('rounded border px-2 py-1')
    expect(box().value).toBe('Call Monday')
  })

  it('mic="none" never shows a mic, flag or not', () => {
    render(<VoiceField id="rx" label="Instructions for the patient" mic="none" value="" onChange={() => undefined} />)
    expect(screen.queryByRole('button', { name: /dictat/i })).toBeNull()
  })
})

describe('D126 dictation field, flag on', () => {
  it('shows a named mic beside the box, and passes axe', async () => {
    render(<Form />)
    expect(screen.getByRole('button', { name: 'Dictate into note for the front desk' })).toBeTruthy()
    expect(box().getAttribute('maxlength')).toBe('500')
    expect(await axeViolations()).toEqual([])
  })

  it('listens, says so, and puts the words in at the cursor as editable text', async () => {
    render(<Form start="Book in two weeks." />)
    box().focus()
    box().setSelectionRange(0, 0)
    fireEvent.select(box())
    await pressMic()
    expect(screen.getByRole('status').textContent).toContain('Listening for note for the front desk')
    expect(box().readOnly).toBe(true)
    act(() => live().say('Morning slot please.'))
    expect(await axeViolations()).toEqual([])
    await pressStop()
    await waitFor(() => expect(box().value).toBe('Morning slot please. Book in two weeks.'))
    expect(box().readOnly).toBe(false)
    expect(screen.getByRole('status').textContent).toContain('Dictation added to note for the front desk')
    await waitFor(() => expect(document.activeElement).toBe(box()))
  })

  it('works on a single-line box too', async () => {
    render(<Form input start="Patient asked" />)
    await pressMic()
    act(() => live().say('to cancel'))
    await pressStop()
    await waitFor(() => expect(box().value).toBe('Patient asked to cancel'))
  })

  it('says when no speech was heard, and the box is unchanged', async () => {
    render(<Form start="As is" />)
    await pressMic()
    await pressStop()
    expect(await screen.findByText(NO_SPEECH)).toBeTruthy()
    expect(box().value).toBe('As is')
    fireEvent.change(box(), { target: { value: 'As is, typed' } })
    expect(screen.queryByText(NO_SPEECH)).toBeNull()
  })

  it('leaves out words past the field’s limit, and says so', async () => {
    render(<Form start="Call" maxLength={12} />)
    await pressMic()
    act(() => live().say('Monday morning early'))
    await pressStop()
    await waitFor(() => expect(box().value).toBe('Call Monday'))
    expect(screen.getByText(/Some words didn’t fit: this field holds up to 12 characters/)).toBeTruthy()
  })

  it('stops when focus leaves the field', async () => {
    render(<Form />)
    await pressMic()
    act(() => live().say('Afternoon'))
    vi.spyOn(document, 'hasFocus').mockReturnValue(true)
    await act(async () => {
      screen.getByRole('button', { name: 'Elsewhere' }).focus()
      await new Promise((r) => setTimeout(r, 0))
    })
    await waitFor(() => expect(box().value).toBe('Afternoon'))
    expect(screen.getByRole('button', { name: 'Dictate into note for the front desk' })).toBeTruthy()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Elsewhere' }))
  })

  it('keeps listening while the browser’s permission prompt has the window', async () => {
    render(<Form />)
    await pressMic()
    vi.spyOn(document, 'hasFocus').mockReturnValue(false)
    await act(async () => {
      ;(document.activeElement as HTMLElement).blur()
      await new Promise((r) => setTimeout(r, 0))
    })
    expect(screen.getByRole('button', { name: 'Stop dictating into note for the front desk' })).toBeTruthy()
  })

  it('stops on Escape', async () => {
    render(<Form />)
    await pressMic()
    act(() => live().say('Escape test'))
    await act(async () => {
      fireEvent.keyDown(screen.getByRole('button', { name: 'Stop dictating into note for the front desk' }), { key: 'Escape' })
      await new Promise((r) => setTimeout(r, 0))
    })
    await waitFor(() => expect(box().value).toBe('Escape test'))
  })

  it('says why when the browser can’t turn speech into text', async () => {
    Object.assign(window, { SpeechRecognition: undefined, webkitSpeechRecognition: undefined })
    render(<Form />)
    await pressMic()
    expect(await screen.findByText(NOTICE.unsupported)).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('says how to fix it when microphone access is blocked', async () => {
    render(<Form />)
    await pressMic()
    act(() => live().onerror?.({ error: 'not-allowed' }))
    expect(await screen.findByText(NOTICE.blocked)).toBeTruthy()
    expect(screen.queryByText(NO_SPEECH)).toBeNull()
  })

  it('says so when the microphone can’t be found', async () => {
    render(<Form />)
    await pressMic()
    act(() => live().onerror?.({ error: 'audio-capture' }))
    expect(await screen.findByText(NOTICE.noMic)).toBeTruthy()
  })
})

describe('insertSpoken', () => {
  it('puts the words at the cursor with spaces where words would touch', () => {
    expect(insertSpoken('', 0, ' Hello ')).toEqual({ text: 'Hello', end: 5, clipped: false })
    expect(insertSpoken('ab', 1, 'x')).toEqual({ text: 'a x b', end: 3, clipped: false })
    expect(insertSpoken('end.', 3, 'here')).toEqual({ text: 'end here.', end: 8, clipped: false })
    expect(insertSpoken('keep', 99, 'more')).toEqual({ text: 'keep more', end: 9, clipped: false })
  })
  it('changes nothing for no words, and clips to the limit', () => {
    expect(insertSpoken('same', 2, '  ')).toEqual({ text: 'same', end: 2, clipped: false })
    expect(insertSpoken('abc', 3, 'defgh', 6)).toEqual({ text: 'abc de', end: 6, clipped: true })
    expect(insertSpoken('abcdef', 6, 'x', 6)).toEqual({ text: 'abcdef', end: 6, clipped: true })
  })
})
