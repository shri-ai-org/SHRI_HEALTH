import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../src/api/client'
import type { CoverSheet } from '../../src/api/generated/model'

const docs = vi.hoisted(() => ({ listPatientDocuments: vi.fn(), lookUpCoverSheet: vi.fn(), createCoverSheet: vi.fn(), fileCoverSheetScan: vi.fn() }))
const upload = vi.hoisted(() => ({ uploadFileFor: vi.fn() }))
vi.mock('../../src/api/generated/endpoints/documents/documents', () => docs)
vi.mock('../../src/features/patients/insurance/cardPhotos', () => upload)

import { codeProblem, FILING_CATEGORIES, fileProblem, fileWithSheet, findCoverSheet, keepsKey, loadPatientDocuments, makeCoverSheet, mediaTabOn, normalizeCode, printedCode, scanFileProblem, sheetProblem } from './media'

const problem = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())

const SHEET: CoverSheet = {
  id: 'cs1',
  code: 'K7PM4XR7',
  status: 'active',
  patient: { id: 'p1', name: { given: ['Test'], family: 'Patient' }, mrn: 'SH-000001', restricted: false },
  fileId: 'f-pdf',
  expiresAt: '2027-01-27T08:00:00Z',
  createdBy: 'u1',
  createdAt: '2026-12-28T08:00:00Z',
}

afterEach(() => vi.clearAllMocks())

describe('media tab', () => {
  it('is off unless the build turns it on', () => {
    expect(mediaTabOn({})).toBe(false)
    expect(mediaTabOn({ VITE_FEATURE_MEDIA_TAB: 'on' })).toBe(true)
  })

  it('reads every page, and says "denied" on 403', async () => {
    docs.listPatientDocuments
      .mockResolvedValueOnce({ status: 200, data: { items: [{ id: 'd1' }], nextCursor: 'c2' } })
      .mockResolvedValueOnce({ status: 200, data: { items: [{ id: 'd2' }] } })
    expect(await loadPatientDocuments('p1')).toEqual({ denied: false, items: [{ id: 'd1' }, { id: 'd2' }], more: false })
    expect(docs.listPatientDocuments).toHaveBeenLastCalledWith('p1', { limit: 100, cursor: 'c2' })
    docs.listPatientDocuments.mockRejectedValueOnce(problem(403, 'permission-denied'))
    expect(await loadPatientDocuments('p1')).toEqual({ denied: true })
  })

  it('makes a cover sheet with the category and one Idempotency-Key', async () => {
    docs.createCoverSheet.mockResolvedValueOnce({ status: 201, data: SHEET })
    await makeCoverSheet('p1', 'lab-report', 'k1')
    expect(docs.createCoverSheet).toHaveBeenCalledWith('p1', { category: 'lab-report' }, { 'Idempotency-Key': 'k1' })
  })
})

describe('cover sheet codes', () => {
  it('normalizes, prints and checks the code before any look-up', () => {
    expect(normalizeCode(' k7pm-4xr7 ')).toBe('K7PM4XR7')
    expect(printedCode('k7pm4xr7')).toBe('K7PM-4XR7')
    expect(codeProblem('k7pm-4xr7')).toBeNull()
    expect(codeProblem('')).toMatch(/Type the code/)
    expect(codeProblem('K7PM-4XR0')).toMatch(/no 0, 1/)
    expect(codeProblem('K7PM4XR')).toMatch(/8 letters/)
  })

  it('sends the code in the body and says each refusal in words', async () => {
    docs.lookUpCoverSheet.mockResolvedValueOnce({ status: 200, data: SHEET })
    expect(await findCoverSheet('k7pm-4xr7')).toEqual({ ok: true, sheet: SHEET })
    expect(docs.lookUpCoverSheet).toHaveBeenCalledWith({ code: 'K7PM4XR7' })
    docs.lookUpCoverSheet.mockRejectedValueOnce(problem(422, 'validation-failed'))
    expect(await findCoverSheet('K7PM4XR8')).toEqual({ ok: false, message: expect.stringMatching(/One character/) })
    docs.lookUpCoverSheet.mockRejectedValueOnce(problem(404, 'not-found'))
    expect(await findCoverSheet('K7PM4XR8')).toEqual({ ok: false, message: 'No cover sheet found for this code. Check the code, or print a new sheet.' })
    // A chart the user may not open reads exactly like an unknown code (Anand, 8141650270).
    docs.lookUpCoverSheet.mockRejectedValueOnce(problem(403, 'break-glass-required'))
    expect(await findCoverSheet('K7PM4XR8')).toEqual({ ok: false, message: 'No cover sheet found for this code. Check the code, or print a new sheet.' })
  })

  it('files only an active sheet for this chart', () => {
    expect(sheetProblem(SHEET, 'p1')).toBeNull()
    expect(sheetProblem({ ...SHEET, status: 'used' }, 'p1')).toMatch(/Already filed/)
    expect(sheetProblem({ ...SHEET, status: 'expired' }, 'p1')).toMatch(/Expired/)
    expect(sheetProblem(SHEET, 'p2')).toMatch(/another patient/)
  })

  it('accepts PDFs and photos up to 20 MiB', () => {
    expect(scanFileProblem(new File(['x'], 'a.pdf', { type: 'application/pdf' }))).toBeNull()
    const big = new File(['x'], 'big.pdf', { type: 'application/pdf' })
    Object.defineProperty(big, 'size', { value: 20 * 1024 * 1024 + 1 })
    expect(scanFileProblem(big)).toMatch(/larger than 20 MB/)
    expect(scanFileProblem(new File(['x'], 'a.txt', { type: 'text/plain' }))).toMatch(/PDF, JPEG/)
    expect(scanFileProblem(new File([], 'a.pdf', { type: 'application/pdf' }))).toMatch(/empty/)
  })
})

describe('filing a scan', () => {
  it('says the 20 MB limit when the server refuses a file as too large', () => {
    expect(fileProblem(problem(413, 'payload-too-large'))).toMatch(/larger than 20 MB/)
  })

  it('files the uploaded scan, with a new key for each try after file-not-ready', async () => {
    docs.fileCoverSheetScan.mockRejectedValueOnce(problem(422, 'file-not-ready')).mockResolvedValueOnce({ status: 201, data: { id: 'd9', title: 'Outside labs' } })
    const keys = ['k3']
    const doc = await fileWithSheet(SHEET, 'f-scan', { title: 'Outside labs', documentDate: '', category: 'referral' }, 'k2', { waits: [0], newKey: () => keys.shift()! })
    expect(doc.id).toBe('d9')
    expect(docs.fileCoverSheetScan).toHaveBeenNthCalledWith(1, 'cs1', { fileId: 'f-scan', title: 'Outside labs', category: 'referral' }, { 'Idempotency-Key': 'k2' })
    expect(docs.fileCoverSheetScan).toHaveBeenNthCalledWith(2, 'cs1', { fileId: 'f-scan', title: 'Outside labs', category: 'referral' }, { 'Idempotency-Key': 'k3' })
  })

  it('keeps the key only after a network error or 5xx', () => {
    expect(keepsKey(problem(422, 'validation-failed'))).toBe(false)
    expect(keepsKey(problem(409, 'conflict'))).toBe(false)
    expect(keepsKey(problem(503, 'service-unavailable'))).toBe(true)
    expect(keepsKey(new ApiError({ type: 'about:blank', title: 'x', status: 0, code: 'service-unavailable' } as never, new Headers(), true))).toBe(true)
  })

  it('never offers after-visit summary for a scan', () => {
    expect(FILING_CATEGORIES).not.toContain('after-visit-summary')
  })
})
