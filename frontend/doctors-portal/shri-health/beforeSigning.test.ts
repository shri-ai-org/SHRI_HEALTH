import { describe, expect, it } from 'vitest'

import type { WrapUpChecklist } from '../../src/api/generated/model'
import { beforeSigning, cardId } from './beforeSigning'

const list = (items: WrapUpChecklist['items'], canSignAndFinish = true): WrapUpChecklist => ({ visitState: 'wrapping-up', canSignAndFinish, items })

describe('Before signing (#635 Stage 2)', () => {
  it('names each item, points it at its card, blocking first', () => {
    const r = beforeSigning(list([
      { kind: 'no-follow-up', blocking: false, message: 'No follow-up was chosen.' },
      { kind: 'draft-prescriptions', blocking: true, message: 'Amlodipine has an allergy alert to confirm.', recordId: 'rx1' },
    ]))
    expect(r.items.map((x) => [x.label, x.card, x.blocking])).toEqual([
      ['Review draft prescriptions', 'prescriptions', true],
      ['Choose a follow-up', 'follow-up', false],
    ])
    expect(r.items[0]!.recordId).toBe('rx1')
    expect(r.canSign).toBe(false)
  })

  it('signs when nothing blocks and the server agrees', () => {
    expect(beforeSigning(list([{ kind: 'no-instructions', blocking: false, message: 'm' }])).canSign).toBe(true)
    expect(beforeSigning(list([], false)).canSign).toBe(false)
  })

  it('names which consent each missing-consent chip is about', () => {
    const r = beforeSigning(list([
      { kind: 'consent-missing', blocking: false, message: 'Required consent not recorded: recording.' },
      { kind: 'consent-missing', blocking: false, message: 'Required consent not recorded: telehealth.' },
      { kind: 'consent-missing', blocking: false, message: 'Procedure consent not on file.' },
    ]))
    expect(r.items.map((x) => x.label)).toEqual(['Consent not on file: recording', 'Consent not on file: telehealth', 'Procedure consent not on file'])
  })

  it('falls back to the server message for a kind it does not know', () => {
    const r = beforeSigning(list([{ kind: 'new-kind' as never, blocking: false, message: 'Something new to check.' }]))
    expect(r.items[0]).toMatchObject({ label: 'Something new to check.', card: 'note' })
    expect(cardId('follow-up')).toBe('visit-card-follow-up')
  })
})
