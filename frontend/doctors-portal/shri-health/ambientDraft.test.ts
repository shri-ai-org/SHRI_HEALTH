import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import { ambientNext, isRecording, recordConsent } from './ambientDraft'

const createRecordingConsent = vi.fn()
vi.mock('../../src/api/generated/endpoints/ai/ai', () => ({ createRecordingConsent: (...a: unknown[]) => createRecordingConsent(...a) }))

afterEach(() => createRecordingConsent.mockReset())

describe('Draft with AI consent and phases (#635 Stage 2)', () => {
  it('records only after consent, pauses, resumes and stops', () => {
    expect(ambientNext('off', 'consented')).toBe('off')
    let p = ambientNext('off', 'open')
    expect(p).toBe('asking-consent')
    expect(isRecording(p)).toBe(false)
    p = ambientNext(p, 'consented')
    expect(isRecording(p)).toBe(true)
    p = ambientNext(p, 'pause')
    expect([p, isRecording(p)]).toEqual(['paused', false])
    expect(ambientNext(ambientNext(p, 'resume'), 'stop')).toBe('stopped')
    expect(ambientNext('asking-consent', 'cancel')).toBe('off')
  })

  it('saves the agreement with an idempotency key', async () => {
    createRecordingConsent.mockResolvedValue({ status: 201, data: { id: 'c1', encounterId: 'e1', patientId: 'p1', agreedAt: 't', recordedBy: { id: 'u' } } })
    const r = await recordConsent('e1', 'key-1')
    expect(createRecordingConsent).toHaveBeenCalledWith({ encounterId: 'e1', patientAgreed: true }, { 'Idempotency-Key': 'key-1' })
    expect(r).toMatchObject({ ok: true, consent: { id: 'c1' } })
  })

  it('says why in plain words when refused', async () => {
    createRecordingConsent.mockRejectedValue(new ApiError({ type: 'about:blank', title: 'x', status: 403, code: 'permission-denied' } as never))
    expect(await recordConsent('e1')).toEqual({ ok: false, message: 'Only a physician (MD) or an advanced practice provider (APP) can record with AI.' })
    createRecordingConsent.mockRejectedValue(new Error('network'))
    expect(await recordConsent('e1')).toMatchObject({ ok: false, message: expect.stringMatching(/Nothing was recorded/) })
  })
})
