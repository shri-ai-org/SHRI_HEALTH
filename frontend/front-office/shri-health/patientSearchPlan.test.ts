import { afterEach, describe, expect, it, vi } from 'vitest'

import { planSearch, searchPatientsOnServer } from './patients'

// Bug 4: search by date of birth in care entry. Synthetic names and dates only (D12).
const TODAY = '2026-12-10'

describe('planSearch: date of birth', () => {
  it('narrows a typed name to a date of birth, in any of the usual forms', () => {
    for (const typed of ['Thompson 04/12/1988', '04/12/1988 Thompson', 'Thompson 4/12/1988', 'Thompson 04-12-1988', 'Thompson 04121988']) {
      expect(planSearch(typed, TODAY)).toEqual({ criteria: { query: 'Thompson', birthDate: '1988-04-12' } })
    }
  })

  it('asks for a name when only a date of birth is typed (the API needs two of name and date)', () => {
    const plan = planSearch('04/12/1988', TODAY)
    expect('needMore' in plan && plan.needMore).toMatch(/last name/)
  })

  it('leaves names, MRNs, impossible or future dates and full phones as they were', () => {
    expect(planSearch('Thompson', TODAY)).toEqual({ criteria: { query: 'Thompson' } })
    expect(planSearch('Thompson 02/30/1988', TODAY)).toEqual({ criteria: { query: 'Thompson 02/30/1988' } })
    expect(planSearch('Thompson 01/01/2030', TODAY)).toEqual({ criteria: { query: 'Thompson 01/01/2030' } })
    expect('criteria' in planSearch('(617) 555-0123', TODAY) && planSearch('(617) 555-0123', TODAY)).toEqual({ criteria: { phone: '+16175550123' } })
  })
})

describe('searchPatientsOnServer', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('sends the date of birth in the request body, never in the URL (D13)', async () => {
    const calls: { url: string; body: string }[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = input instanceof Request ? input.url : String(input)
      const body = input instanceof Request ? await input.clone().text() : String(init?.body ?? '')
      calls.push({ url, body })
      return new Response(JSON.stringify({ items: [], nextCursor: null }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }))
    await searchPatientsOnServer({ query: 'Thompson', birthDate: '1988-04-12' })
    // No request of any kind carries the date in its URL.
    expect(calls.some((c) => c.url.includes('1988'))).toBe(false)
    const search = calls.filter((c) => /\/patients\/search$/.test(c.url))
    expect(search).toHaveLength(1)
    expect(JSON.parse(search[0]!.body).criteria).toEqual({ query: 'Thompson', birthDate: '1988-04-12' })
  })
})
