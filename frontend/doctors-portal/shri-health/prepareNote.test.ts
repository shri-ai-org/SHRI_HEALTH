import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { useClinical } from './clinical'

// "Prepare today's note" (D127, #583): the same draft request as "Draft with AI", plus
// includeChartHistory. The server here answers the template list and refuses the draft after it is
// read, so nothing lands in the note; the visit has no notes yet. Synthetic IDs only.
const ENC = '00000000-0000-4000-8000-0000000e0001'
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/problem+json' } })
let drafts: Array<Record<string, unknown>> = []

vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
  if (url.includes('/note-templates')) return json(200, { items: [{ id: 'tpl-soap', code: 'SOAP', name: 'SOAP' }], nextCursor: null })
  if (url.endsWith('/ai/note-drafts') && init?.method === 'POST') {
    drafts.push(JSON.parse(String(init.body)) as Record<string, unknown>)
    return json(422, { type: 'about:blank', title: 'Stop here', status: 422, code: 'validation-failed' })
  }
  return json(200, { items: [], nextCursor: null })
})

// The visit's note is read first (empty here), as when the screen opens: the store suspends on it.
beforeAll(async () => {
  try {
    useClinical.getState().note(ENC)
  } catch (pending) {
    await pending
  }
})
beforeEach(() => {
  drafts = []
})
afterAll(() => vi.unstubAllGlobals())

describe('draftWithAi', () => {
  it('"Prepare today\'s note" asks for the chart as background', async () => {
    await expect(useClinical.getState().draftWithAi(ENC, 'Follow-up for diabetes, feeling well.', { includeChartHistory: true })).rejects.toThrow()
    expect(drafts).toEqual([{ encounterId: ENC, dictation: 'Follow-up for diabetes, feeling well.', templateId: 'tpl-soap', includeChartHistory: true }])
  })

  it('"Draft with AI" sends no chart history', async () => {
    await expect(useClinical.getState().draftWithAi(ENC, 'Sore throat for two days.')).rejects.toThrow()
    expect(drafts).toHaveLength(1)
    expect(drafts[0]).not.toHaveProperty('includeChartHistory')
  })
})
