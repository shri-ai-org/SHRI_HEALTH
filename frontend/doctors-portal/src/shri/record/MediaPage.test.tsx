import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { PATIENTS } from '@/data/kit'
import { ApiError } from '../../../../src/api/client'

const media = vi.hoisted(() => ({ loadPatientDocuments: vi.fn(), findCoverSheet: vi.fn(), makeCoverSheet: vi.fn(), uploadScan: vi.fn(), fileWithSheet: vi.fn() }))
const perms = vi.hoisted(() => ({ can: true }))
vi.mock('../../../shri-health/media', async (importOriginal) => ({ ...(await importOriginal<typeof import('../../../shri-health/media')>()), ...media }))
vi.mock('../../../shri-health/opd', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../shri-health/opd')>()),
  hasPermission: () => perms.can,
}))

// The mic needs the signed-in session; its own tests cover it (VoiceField.test.tsx).
vi.mock('../ui/VoiceField', () => ({
  VoiceField: ({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (v: string) => void }) => (
    <>
      <label htmlFor={id}>{label}</label>
      <input id={id} value={value} onChange={(e) => onChange(e.target.value)} />
    </>
  ),
}))

import { Media } from './MediaPage'

const P = PATIENTS[0]
const DOC = {
  id: 'd1',
  patientId: P.id,
  category: 'lab-report',
  title: 'Outside lab results',
  origin: 'scan',
  status: 'current',
  documentDate: '2026-12-01',
  fileId: 'f1',
  contentType: 'application/pdf',
  createdBy: 'u1',
  createdAt: '2026-12-02T10:00:00Z',
  updatedAt: '2026-12-02T10:00:00Z',
}

beforeEach(() => {
  // jsdom has no ResizeObserver or matchMedia, which the dialog reads.
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
})
afterEach(() => {
  vi.unstubAllGlobals()
  cleanup()
  vi.clearAllMocks()
  perms.can = true
})

describe('Media tab', () => {
  it('lists documents with type, U.S. date and source, and passes axe', async () => {
    media.loadPatientDocuments.mockResolvedValueOnce({ denied: false, items: [DOC], more: false })
    const { container } = render(<Media patient={P} />)
    expect(await screen.findByText('Outside lab results')).toBeTruthy()
    expect(screen.getByText(/Lab report · Dec 1, 2026 · Scan/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Open Outside lab results' })).toBeTruthy()
    expect(await axeViolations(container)).toEqual([])
  })

  it('says what to do when there is nothing yet, and hides filing from a role that cannot file', async () => {
    media.loadPatientDocuments.mockResolvedValueOnce({ denied: false, items: [], more: false })
    perms.can = false
    render(<Media patient={P} />)
    expect(await screen.findByText('No documents have been filed for this patient yet.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'File a scan' })).toBeNull()
  })

  it('says a refusal in words, and offers Try again on a failure', async () => {
    media.loadPatientDocuments.mockResolvedValueOnce({ denied: true })
    render(<Media patient={P} />)
    expect(await screen.findByText("Your role can't read this patient's documents.")).toBeTruthy()
    cleanup()
    media.loadPatientDocuments.mockRejectedValueOnce(new Error('down')).mockResolvedValueOnce({ denied: false, items: [DOC], more: false })
    render(<Media patient={P} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Outside lab results')).toBeTruthy()
  })

  it('files a scan only after the code names this patient', async () => {
    media.loadPatientDocuments.mockResolvedValue({ denied: false, items: [], more: false })
    media.findCoverSheet.mockResolvedValueOnce({
      ok: true,
      sheet: { id: 'cs1', code: 'K7PM4XR7', status: 'active', patient: { id: 'other', name: { given: ['Test'], family: 'Other' }, mrn: 'SH-2', restricted: false } },
    })
    render(<Media patient={P} />)
    fireEvent.click(await screen.findByRole('button', { name: 'File a scan' }))
    fireEvent.change(screen.getByLabelText(/Code on the cover sheet/), { target: { value: 'k7pm-4xr7' } })
    fireEvent.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByText(/This sheet is for another patient/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'File the scan' })).toBeNull()
  })

  it('after a refusal, files again with a new key and without uploading the scan again', async () => {
    media.loadPatientDocuments.mockResolvedValue({ denied: false, items: [], more: false })
    media.findCoverSheet.mockResolvedValueOnce({
      ok: true,
      sheet: { id: 'cs1', code: 'K7PM4XR7', status: 'active', patient: { id: P.id, name: { given: ['Test'], family: 'Patient' }, mrn: 'SH-1', restricted: false } },
    })
    media.uploadScan.mockResolvedValue('f-scan')
    media.fileWithSheet
      .mockRejectedValueOnce(new ApiError({ type: 'about:blank', title: 'bad date', status: 422, code: 'validation-failed' } as never))
      .mockResolvedValueOnce({ id: 'd9', title: 'Outside labs' })
    render(<Media patient={P} />)
    fireEvent.click(await screen.findByRole('button', { name: 'File a scan' }))
    fireEvent.change(screen.getByLabelText(/Code on the cover sheet/), { target: { value: 'k7pm-4xr7' } })
    fireEvent.click(screen.getByRole('button', { name: 'Look up' }))
    expect(await screen.findByLabelText('Document type')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Scanned file/), { target: { files: [new File(['x'], 'scan.pdf', { type: 'application/pdf' })] } })
    fireEvent.click(screen.getByRole('button', { name: 'File the scan' }))
    expect(await screen.findByText(/Couldn't file the scan/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Document date/), { target: { value: '2026-12-01' } })
    fireEvent.click(screen.getByRole('button', { name: 'File the scan' }))
    expect(await screen.findByText(/Filed "Outside labs"/)).toBeTruthy()
    expect(media.uploadScan).toHaveBeenCalledTimes(1)
    const [first, second] = media.fileWithSheet.mock.calls
    expect(second[2]).toEqual(expect.objectContaining({ documentDate: '2026-12-01' }))
    expect(second[3]).not.toBe(first[3])
  })
})
