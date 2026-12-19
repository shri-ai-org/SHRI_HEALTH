import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axeViolations } from '../../../../src/test/axe'
import { appendSpeech, DictationField, dictationNotice } from './DictationField'

// The front office's dictation field (D126). The browser's recognizer is a stand-in each test
// drives; synthetic words only.

class FakeRecognition {
  static all: FakeRecognition[] = []
  lang = ''
  continuous = false
  interimResults = true
  started = 0
  stopped = 0
  onresult: ((e: unknown) => void) | null = null
  onerror: ((e: { error: string }) => void) | null = null
  onend: (() => void) | null = null
  constructor() {
    FakeRecognition.all.push(this)
  }
  start() {
    this.started += 1
  }
  stop() {
    this.stopped += 1
    this.onend?.()
  }
  abort() {}
  say(transcript: string) {
    this.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript }], { isFinal: true })] })
  }
}
const live = () => FakeRecognition.all[FakeRecognition.all.length - 1]!

function Harness({ initial = '' }: { initial?: string }) {
  const [value, setValue] = useState(initial)
  return <DictationField id="why" label="Why is it turned off?" value={value} onChange={setValue} />
}

beforeEach(() => {
  FakeRecognition.all = []
  Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true })
  Object.assign(window, { SpeechRecognition: FakeRecognition })
})
afterEach(() => {
  vi.unstubAllEnvs()
  delete (window as unknown as { SpeechRecognition?: unknown }).SpeechRecognition
  delete (document as unknown as { hidden?: boolean }).hidden
})

describe('DictationField', () => {
  it('shows no mic with the flag off: the box is a plain text area', () => {
    render(<Harness />)
    expect(screen.getByLabelText('Why is it turned off?')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Dictate/ })).toBeNull()
  })

  it('shows no mic where the browser cannot listen, even with the flag on', () => {
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    delete (window as unknown as { SpeechRecognition?: unknown }).SpeechRecognition
    render(<Harness />)
    expect(screen.queryByRole('button', { name: /Dictate/ })).toBeNull()
  })

  it('writes what is said after the text already there, and keeps listening until Stop', async () => {
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    const user = userEvent.setup()
    render(<Harness initial="Pilot paused." />)
    await user.click(screen.getByRole('button', { name: 'Dictate into Why is it turned off?' }))
    expect(live().lang).toBe('en-US')
    expect(screen.getByRole('button', { name: 'Stop dictating into Why is it turned off?' }).getAttribute('aria-pressed')).toBe('true')
    act(() => live().say('waiting for the vendor review'))
    expect((screen.getByLabelText('Why is it turned off?') as HTMLTextAreaElement).value).toBe('Pilot paused. waiting for the vendor review')
    // The browser pauses on its own; the take goes on.
    act(() => live().onend?.())
    expect(live().started).toBe(2)
    await user.click(screen.getByRole('button', { name: 'Stop dictating into Why is it turned off?' }))
    expect(screen.getByRole('button', { name: 'Dictate into Why is it turned off?' }).getAttribute('aria-pressed')).toBe('false')
    expect(await axeViolations()).toEqual([])
  })

  it('stops listening when the tab is hidden, keeping what was heard', async () => {
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    const user = userEvent.setup()
    render(<Harness initial="Pilot paused." />)
    await user.click(screen.getByRole('button', { name: 'Dictate into Why is it turned off?' }))
    act(() => live().say('waiting for the vendor review'))
    Object.defineProperty(document, 'hidden', { configurable: true, value: true })
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(live().stopped).toBe(1)
    expect(live().started).toBe(1)
    expect(screen.getByRole('button', { name: 'Dictate into Why is it turned off?' }).getAttribute('aria-pressed')).toBe('false')
    expect((screen.getByLabelText('Why is it turned off?') as HTMLTextAreaElement).value).toBe('Pilot paused. waiting for the vendor review')
  })

  it('says why it stopped when the microphone is blocked', async () => {
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    const user = userEvent.setup()
    render(<Harness />)
    await user.click(screen.getByRole('button', { name: 'Dictate into Why is it turned off?' }))
    act(() => live().onerror?.({ error: 'not-allowed' }))
    act(() => live().onend?.())
    expect(screen.getByText('The microphone is blocked for this site. Allow it in the browser, or type instead.')).toBeTruthy()
    expect(live().started).toBe(1)
  })
})

describe('the helpers', () => {
  it('joins takes with one space and ignores silence', () => {
    expect(appendSpeech('', ' hello ')).toBe('hello')
    expect(appendSpeech('Paused. ', 'for review')).toBe('Paused. for review')
    expect(appendSpeech('Paused.', '   ')).toBe('Paused.')
  })
  it('needs no message for silence or a stop', () => {
    expect(dictationNotice('no-speech')).toBeNull()
    expect(dictationNotice('aborted')).toBeNull()
    expect(dictationNotice('network')).toMatch(/connection/)
  })
})
