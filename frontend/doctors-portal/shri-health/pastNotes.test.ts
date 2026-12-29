import { beforeEach, describe, expect, it, vi } from 'vitest'

const listEncounters = vi.fn()
const listNotes = vi.fn()
const getNote = vi.fn()
vi.mock('../../src/api/generated/endpoints/encounters/encounters', () => ({
  listPatientEncounters: (...a: unknown[]) => listEncounters(...a),
  listEncounterNotes: (...a: unknown[]) => listNotes(...a),
  listNoteVersions: vi.fn(),
  getNote: (...a: unknown[]) => getNote(...a),
}))

import { pastNotesFor } from './record'
import { forgetAll, start } from './resource'

const PID = '0b6f2a52-6a1e-4c1e-9f55-2d3c4b5a6e7f'
const settle = async () => {
  for (;;) {
    try {
      return pastNotesFor(PID)
    } catch (p) {
      if (!(p instanceof Promise)) throw p
      await p
    }
  }
}

// dep, 29 Dec: a chart with nine visits took 14 seconds to open, its notes read one after another.
describe('past notes of a chart', () => {
  let now = 0
  let most = 0
  const slow = async <T>(value: T): Promise<T> => {
    most = Math.max(most, ++now)
    await new Promise((r) => setTimeout(r, 5))
    now--
    return value
  }

  beforeEach(() => {
    forgetAll()
    now = most = 0
    for (const f of [listEncounters, listNotes, getNote]) f.mockReset()
    const visits = Array.from({ length: 9 }, (_, i) => ({ id: `e${i}`, types: [{ text: `Visit ${i}` }] }))
    listEncounters.mockResolvedValue({ status: 200, data: { items: visits } })
    listNotes.mockImplementation((id: string) => slow({ status: 200, data: { items: [{ id: `n-${id}`, status: 'final' }, { id: `d-${id}`, status: 'draft' }] } }))
    getNote.mockImplementation((id: string) => slow({ status: 200, data: {
      id, title: 'Note', signedAt: `2026-0${Number(id.slice(-1)) + 1}-05T17:00:00Z`, author: { displayName: 'Dev MD' }, sections: [{ code: '51848-0', text: `Assessment ${id}` }],
    } }))
  })

  it('reads several visits at a time, never more than six, and lists the signed notes newest first', async () => {
    const notes = await settle()
    expect(notes.map((n) => n.id)).toEqual(['n-e8', 'n-e7', 'n-e6', 'n-e5', 'n-e4', 'n-e3', 'n-e2', 'n-e1', 'n-e0'])
    expect(notes[0]).toMatchObject({ assessment: 'Assessment n-e8', setting: 'Visit 8', by: 'Dev MD' })
    expect(getNote).toHaveBeenCalledTimes(9)
    expect(most).toBe(6)
  })

  it('a chart started early reads its notes once', async () => {
    start(() => pastNotesFor(PID))
    start(() => pastNotesFor(PID))
    expect(await settle()).toHaveLength(9)
    expect(listEncounters).toHaveBeenCalledTimes(1)
  })

  it('a note that can’t be read fails the list, as before', async () => {
    getNote.mockRejectedValueOnce(new Error('network'))
    start(() => pastNotesFor(PID))
    await expect(settle()).rejects.toThrow('network')
  })
})
