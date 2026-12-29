import { describe, expect, it } from 'vitest'

import { statusOf } from '../src/components/outpatient/OutpatientList'
import type { OutpatientRow } from '../src/domain/outpatientSelectors'

// Live test 28 Dec: a roomed row showed "Waiting for consultation" and a second "Roomed" badge.
// One status per row now. Synthetic rows only.
const row = (serverVisitStatus?: string) => ({ stage: 'waiting', appointment: { status: 'Checked-in', serverVisitStatus }, token: null }) as unknown as OutpatientRow

describe('the Outpatients row status', () => {
  it('reads Ready for clinician for a roomed visit', () => {
    expect(statusOf(row('roomed'))).toEqual({ label: 'Ready for clinician', tone: 'stable', note: null })
  })

  it('keeps Waiting for consultation for a checked-in visit not yet roomed', () => {
    expect(statusOf(row('checked-in')).label).toBe('Waiting for consultation')
  })

  it('says when the note is not signed yet, once the patient has been with the clinician, and holds nothing up', () => {
    const at = (stage: string, noteSigned?: boolean) => ({ stage, appointment: { status: 'Completed', noteSigned }, token: { status: 'Completed', consultingMinutes: 5 } }) as unknown as OutpatientRow
    expect(statusOf(at('done', false))).toEqual({ label: 'Completed', tone: 'stable', note: 'Note not signed yet' })
    expect(statusOf(at('in-room', false)).note).toBe('In the room for 5 min · Note not signed yet')
    expect(statusOf(at('done', true)).note).toBeNull()
    expect(statusOf(at('done')).note).toBeNull()
  })
})
