import { beforeEach, describe, expect, it, vi } from 'vitest'

const list = vi.fn()
vi.mock('../../src/api/generated/endpoints/encounters/encounters', () => ({
  listPatientEncounters: (...a: unknown[]) => list(...a),
  listEncounterNotes: vi.fn(),
  listNoteVersions: vi.fn(),
  getNote: vi.fn(),
}))

import { openVisitOf } from './record'
import { forgetAll } from './resource'

const PID = '0b6f2a52-6a1e-4c1e-9f55-2d3c4b5a6e7f'

async function settle(id: string) {
  try {
    return openVisitOf(id)
  } catch (p) {
    await p
    return openVisitOf(id)
  }
}

describe('openVisitOf', () => {
  beforeEach(() => {
    forgetAll()
    list.mockReset()
  })

  it('finds an in-progress visit that is not on the board', async () => {
    list.mockResolvedValue({
      status: 200,
      data: { items: [{ id: 'e2', status: 'in-progress', startedAt: '2026-12-27T17:40:00Z' }, { id: 'e1', status: 'finished', startedAt: '2026-12-01T17:00:00Z' }] },
    })
    const v = await settle(PID)
    expect(v).toMatchObject({ status: 'in-progress' })
  })

  it('says there is no open visit when every visit is finished', async () => {
    list.mockResolvedValue({ status: 200, data: { items: [{ id: 'e1', status: 'finished', startedAt: '2026-12-01T17:00:00Z' }] } })
    expect(await settle(PID)).toBeNull()
  })

  it('never claims "no open visit" when the server did not answer', async () => {
    list.mockResolvedValue({ status: 403, data: {} })
    expect(await settle(PID)).toBe('unknown')
    forgetAll()
    list.mockRejectedValue(new Error('offline'))
    expect(await settle(PID)).toBe('unknown')
  })

  it('does not call the server for a sample patient', () => {
    expect(openVisitOf('P-1001')).toBeNull()
    expect(list).not.toHaveBeenCalled()
  })
})
