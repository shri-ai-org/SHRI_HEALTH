import { describe, expect, it } from 'vitest'

import { ownVisits, type OpdRow } from './opd'

// Synthetic only (D12). The home's count and its list are both ownVisits, so they can't disagree
// (#635 0.5b; Vimal's recording, 29 Dec: the count said 14, then 11).
const row = (patientId: string, providerId?: string) => ({ patientId, providerId }) as OpdRow
const board = [row('a', 'dr1'), row('b', 'dr2'), row('c', 'dr1'), row('d')]

describe('ownVisits', () => {
  it("gives a provider their own visits, in the board's order", () => {
    expect(ownVisits(board, 'dr1').map((r) => r.patientId)).toEqual(['a', 'c'])
    expect(ownVisits(board, 'dr3')).toEqual([])
  })
  it('gives everyone to a user not linked to a provider', () => {
    expect(ownVisits(board, undefined)).toHaveLength(4)
  })
})
