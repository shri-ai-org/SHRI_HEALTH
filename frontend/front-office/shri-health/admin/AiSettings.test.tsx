import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../src/api/client'
import { axeViolations } from '../../../src/test/axe'
import type { AiSettings, AiSettingsUpdate } from '../../../src/api/generated/model'
import { setClinicTimeZone } from '../../src/domain/time'
import { sectionsFor } from './access'
import { AiSettingsPage, type AiSettingsData } from './AiSettingsPage'
import { aiSettingsOn, changesBetween, featureName, needsReason, settingsProblem, showAiSettings, toDraft, updateBody, type SettingsRead } from './aiSettings'

// Administration > AI features (D125, D128): the settings as read, the changes, the reason a
// turn-off needs, Save with If-Match, and each refusal. The calls are passed in; synthetic only.
vi.mock('./access', async (actual) => ({ ...(await actual<object>()), useAdminAccess: () => ({ isAdmin: true, permissions: null }) }))

const SETTINGS: AiSettings = {
  clinicEnabled: true,
  features: [
    { feature: 'chart-summary', enabled: true, updatedAt: '2026-12-03T17:05:00Z' },
    { feature: 'assistant', enabled: true, roles: ['MD', 'APP', 'RN', 'MA'] },
    { feature: 'future-thing', enabled: false },
  ],
}

function data(answers: { load?: SettingsRead[]; save?: SettingsRead[] } = {}) {
  const saves: Array<[AiSettingsUpdate, string]> = []
  let loads = 0
  const d: AiSettingsData = {
    load: () => {
      loads++
      return Promise.resolve(answers.load?.shift() ?? { kind: 'ok', settings: SETTINGS, etag: '"3"' })
    },
    save: (body, etag) => {
      saves.push([body, etag])
      return Promise.resolve(answers.save?.shift() ?? { kind: 'ok', settings: { ...SETTINGS, features: SETTINGS.features.map((f) => (f.feature === 'assistant' ? { ...f, roles: ['MD', 'APP', 'RN'] } : f)) }, etag: '"4"' })
    },
  }
  return { d, saves, loads: () => loads }
}

async function open(d: AiSettingsData, mayChange = true) {
  await act(async () => {
    render(<AiSettingsPage data={d} mayChange={mayChange} />)
  })
}
async function click(el: HTMLElement) {
  await act(async () => {
    fireEvent.click(el)
  })
}

beforeEach(() => {
  setClinicTimeZone('America/Los_Angeles')
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe('the data layer', () => {
  it('is off unless VITE_FEATURE_ADMIN_AI_SETTINGS is on, and needs ai-settings:read', () => {
    expect(aiSettingsOn({})).toBe(false)
    expect(showAiSettings(new Set(['ai-settings:read']), { VITE_FEATURE_ADMIN_AI_SETTINGS: 'on' })).toBe(true)
    expect(showAiSettings(new Set(), { VITE_FEATURE_ADMIN_AI_SETTINGS: 'on' })).toBe(false)
    expect(sectionsFor(new Set(['ai-settings:read'])).map((s) => s.path)).not.toContain('ai-features')
  })
  it('names features in plain words and shows an unknown one as it is', () => {
    expect(featureName('order-suggestion')).toBe('Order suggestions')
    expect(featureName('future-thing')).toBe('future-thing')
  })
  it('lists the changes, sends only changed features, and puts the reason only on a feature turned off', () => {
    const was = toDraft(SETTINGS)
    const now = { ...was, features: was.features.map((f) => (f.feature === 'assistant' ? { ...f, roles: ['MD', 'APP', 'RN', 'FD'] } : f.feature === 'chart-summary' ? { ...f, enabled: false } : f)) }
    expect(changesBetween(was, now).map((c) => c.text)).toEqual(['Chart summary: off', 'Assistant for medical assistants: off', 'Assistant for front desk: on'])
    expect(needsReason(was, now)).toBe(true)
    expect(updateBody(was, now, ' Pilot paused ')).toEqual({
      clinicEnabled: true,
      features: [
        { feature: 'chart-summary', enabled: false, reason: 'Pilot paused' },
        // The feature stays on: no reason (the contract allows one only when `enabled` is false).
        { feature: 'assistant', enabled: true, roles: ['MD', 'APP', 'RN', 'FD'] },
      ],
    })
  })
  it('turning something on needs no reason', () => {
    const was = toDraft(SETTINGS)
    const now = { ...was, features: was.features.map((f) => (f.feature === 'assistant' ? { ...f, roles: [...f.roles!, 'FD'] } : f)) }
    expect(needsReason(was, now)).toBe(false)
    expect(updateBody(was, now, '').features?.[0]).not.toHaveProperty('reason')
  })
  it.each([
    [401, 'session-expired'],
    [403, 'forbidden'],
    [412, 'stale'],
    [422, 'invalid'],
    [429, 'rate-limited'],
    [500, 'error'],
  ])('%i reads as %s', (status, kind) => {
    expect(settingsProblem(new ApiError({ type: 'about:blank', title: 'x', status, code: 'x' } as never, new Headers())).kind).toBe(kind)
  })
})

describe('AiSettingsPage', () => {
  it('shows the clinic switch, the features in plain words, per-role switches and the last change in Pacific time', async () => {
    await open(data().d)
    expect(screen.getByRole('switch', { name: 'AI features for the clinic' })).toBeTruthy()
    const list = screen.getByRole('list', { name: 'AI features' })
    expect(within(list).getByRole('switch', { name: 'Chart summary' })).toBeTruthy()
    expect(within(list).getByRole('switch', { name: 'future-thing' })).toBeTruthy()
    expect((within(list).getByRole('switch', { name: 'Assistant for medical assistants' }) as HTMLInputElement).checked).toBe(true)
    expect((within(list).getByRole('switch', { name: 'Assistant for front desk' }) as HTMLInputElement).checked).toBe(false)
    expect(list.textContent).toContain('Last changed Dec 3, 2026, 9:05 AM')
    expect(await axeViolations()).toEqual([])
  })

  it('keeps at least one role on: the last one can’t be unticked, and the feature’s switch is named instead (#597)', async () => {
    await open(data().d)
    for (const r of ['physicians', 'advanced practice providers', 'nurses']) await click(screen.getByRole('switch', { name: `Assistant for ${r}` }))
    const last = screen.getByRole('switch', { name: 'Assistant for medical assistants' }) as HTMLInputElement
    expect(last.checked).toBe(true)
    expect(last.disabled).toBe(true)
    expect(screen.getByText('Keep at least one role. To turn Assistant off for everyone, use its switch above.')).toBeTruthy()
    expect((screen.getByRole('switch', { name: 'Assistant for physicians' }) as HTMLInputElement).disabled).toBe(false)
    expect(await axeViolations()).toEqual([])
  })

  it('sends no reason when a role is taken away and the feature stays on, saving over the version read', async () => {
    const { d, saves } = data()
    await open(d)
    await click(screen.getByRole('switch', { name: 'Assistant for medical assistants' }))
    await click(screen.getByRole('button', { name: 'Save' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByRole('list', { name: 'Changes to save' }).textContent).toBe('Assistant for medical assistants: off')
    expect(within(dialog).queryByLabelText(/Why is it turned off/)).toBeNull()
    await click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(saves).toEqual([[{ clinicEnabled: true, features: [{ feature: 'assistant', enabled: true, roles: ['MD', 'APP', 'RN'] }] }, '"3"']])
    expect(screen.getByText('Saved. The changes apply from the next AI request.')).toBeTruthy()
  })

  it('asks for a reason when a feature is turned off, and sends it with that feature only', async () => {
    const { d, saves } = data()
    await open(d)
    await click(screen.getByRole('switch', { name: 'Chart summary' }))
    await click(screen.getByRole('button', { name: 'Save' }))
    const dialog = screen.getByRole('dialog')
    const confirm = within(dialog).getByRole('button', { name: 'Save' })
    expect(confirm.hasAttribute('disabled')).toBe(true)
    await act(async () => {
      fireEvent.change(within(dialog).getByLabelText(/Why is it turned off/), { target: { value: 'Pilot paused' } })
    })
    await click(confirm)
    expect(saves).toEqual([[{ clinicEnabled: true, features: [{ feature: 'chart-summary', enabled: false, reason: 'Pilot paused' }] }, '"3"']])
  })

  it('with dictation off, the reason is the plain box as before, with no mic', async () => {
    await open(data().d)
    await click(screen.getByRole('switch', { name: 'Chart summary' }))
    await click(screen.getByRole('button', { name: 'Save' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByLabelText(/Why is it turned off/).tagName).toBe('TEXTAREA')
    expect(within(dialog).queryByRole('button', { name: /Dictate/ })).toBeNull()
  })

  it('with dictation on (D126), a spoken reason goes into the box and is sent with the feature turned off', async () => {
    // A stand-in for the browser's recognizer; synthetic words only.
    const heard: Array<{ onresult: ((e: unknown) => void) | null }> = []
    vi.stubEnv('VITE_FEATURE_DICTATION_FIELDS', 'on')
    vi.stubGlobal('isSecureContext', true)
    vi.stubGlobal('SpeechRecognition', class {
      onresult: ((e: unknown) => void) | null = null
      onerror = null
      onend: (() => void) | null = null
      constructor() {
        heard.push(this)
      }
      start() {}
      stop() {
        this.onend?.()
      }
      abort() {}
    })
    const { d, saves } = data()
    await open(d)
    await click(screen.getByRole('switch', { name: 'Chart summary' }))
    await click(screen.getByRole('button', { name: 'Save' }))
    const dialog = screen.getByRole('dialog')
    await click(within(dialog).getByRole('button', { name: 'Dictate into Why is it turned off?' }))
    act(() => heard[0]!.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript: 'Pilot paused' }], { isFinal: true })] }))
    expect((within(dialog).getByRole('textbox', { name: /Why is it turned off/ }) as HTMLTextAreaElement).value).toBe('Pilot paused')
    await click(within(dialog).getByRole('button', { name: 'Stop dictating into Why is it turned off?' }))
    await click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(saves).toEqual([[{ clinicEnabled: true, features: [{ feature: 'chart-summary', enabled: false, reason: 'Pilot paused' }] }, '"3"']])
  })

  it('says someone else changed them on a 412, and reloads', async () => {
    const { d, loads } = data({ save: [{ kind: 'problem', problem: { kind: 'stale' } }] })
    await open(d)
    await click(screen.getByRole('switch', { name: 'Assistant for front desk' }))
    await click(screen.getByRole('button', { name: 'Save' }))
    await click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Save' }))
    expect(screen.getByText('Someone else changed these settings. Reload to see the current ones.')).toBeTruthy()
    await click(screen.getByRole('button', { name: 'Reload' }))
    expect(loads()).toBe(2)
  })

  it('shows nothing to change for a 403', async () => {
    await open(data({ load: [{ kind: 'problem', problem: { kind: 'forbidden' } }] }).d)
    expect(screen.getByText('Your account can’t see the AI settings.')).toBeTruthy()
    expect(screen.queryByRole('switch')).toBeNull()
  })

  it('is read-only without ai-settings:update', async () => {
    await open(data().d, false)
    expect((screen.getByRole('switch', { name: 'AI features for the clinic' }) as HTMLInputElement).disabled).toBe(true)
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull()
    expect(screen.getByText('Only an administrator can change these settings.')).toBeTruthy()
  })
})
