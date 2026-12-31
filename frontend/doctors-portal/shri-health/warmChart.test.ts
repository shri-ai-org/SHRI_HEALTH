import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { asked, never } = vi.hoisted(() => {
  const asked: string[] = []
  /** A list that never answers: whatever is asked for was asked for without waiting for it. */
  const never = (name: string) => () => {
    asked.push(name)
    return new Promise<never>(() => undefined)
  }
  return { asked, never }
})
vi.mock('../../src/api/generated/endpoints/encounters/encounters', () => ({ listPatientEncounters: never('visits'), listEncounterNotes: vi.fn(), listNoteVersions: vi.fn(), getNote: vi.fn() }))
vi.mock('./results', () => ({ labResultsOf: () => never('labs')(), imagingReportsOf: () => never('imaging')() }))
vi.mock('./vitals', () => ({ vitalsFor: () => never('vitals')() }))
vi.mock('./history', () => ({ problemsOf: () => never('problems')() }))
vi.mock('./medications', () => ({ medicationsFor: () => never('medications')() }))
vi.mock('./patientImaging', () => ({ warmPatientScans: () => void never('scans')() }))
vi.mock('./opd', () => ({ warmBoard: () => void never('board')(), encounterOfToday: vi.fn() }))
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', () => ({ listAppointments: never('appointments') }))

import { forget, read, start, useWhenRead } from './resource'
import { warmChart } from './warmChart'

const PID = '0b6f2a52-6a1e-4c1e-9f55-2d3c4b5a6e7f'

describe('opening a chart', () => {
  beforeEach(() => {
    asked.length = 0
    forget(`pastnotes:${PID}`)
    forget(`appointments:${PID}`)
  })

  it('asks for every part of the Overview at once, waiting for none', () => {
    warmChart(PID, true)
    expect([...new Set(asked)].sort()).toEqual(['appointments', 'board', 'imaging', 'labs', 'medications', 'problems', 'scans', 'visits', 'vitals'])
  })

  it('asks only for the tabs’ counts on the other parts', () => {
    warmChart(PID, false)
    expect([...new Set(asked)].sort()).toEqual(['appointments', 'imaging', 'labs', 'visits'])
  })

  it('asks for nothing for a patient that is not the server’s', () => {
    warmChart('p-1', true)
    expect(asked).toEqual([])
  })
})

describe('start', () => {
  it('asks once, and leaves a value that failed for its reader to show', async () => {
    forget('x')
    const load = vi.fn(() => Promise.reject(new Error('no')))
    start(() => read('x', load))
    await new Promise((r) => setTimeout(r, 0))
    start(() => read('x', load))
    expect(load).toHaveBeenCalledTimes(1)
    expect(() => read('x', load)).toThrow('no')
  })
})

describe('useWhenRead', () => {
  it('gives nothing until the value is there, then the value', async () => {
    forget('late')
    let arrive = (_: number) => {}
    const load = () => new Promise<number>((r) => (arrive = r))
    const { result } = renderHook(() => useWhenRead(() => read('late', load)))
    expect(result.current).toBeUndefined()
    await act(async () => arrive(9))
    expect(result.current).toBe(9)
  })

  it('gives nothing for a value that could not be read', async () => {
    forget('none')
    const { result } = renderHook(() => useWhenRead(() => read('none', () => Promise.reject(new Error('no')))))
    await act(async () => undefined)
    expect(result.current).toBeUndefined()
  })
})
