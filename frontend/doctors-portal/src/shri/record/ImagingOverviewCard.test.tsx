import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { PATIENTS } from '@/data/kit'
import type { ImagingReportRow, ReadList } from '../../../shri-health/results'
import { useImaging } from '../state/imaging'
import { ImagingOverviewCard, studyType } from './ImagingOverviewCard'

// Synthetic report and an opaque test URL; no image file is added (D12).
const IMAGE = { id: 'img-1', caption: 'Lumbar spine MRI, sagittal T2', label: 'Sagittal T2', contentType: 'image/png', sizeBytes: 1200 }
const REPORT = {
  id: 'rep-1',
  name: 'MR lumbar spine without contrast',
  status: 'final',
  studiedAt: '2026-11-20T17:00:00Z',
  performer: 'Dev Radiologist',
  impression: 'Degenerative disc disease at L4-L5.',
  text: 'Findings: synthetic report text.',
  images: [IMAGE],
} as unknown as ImagingReportRow

vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))

let list: ReadList<ImagingReportRow> = { items: [REPORT], denied: false } as ReadList<ImagingReportRow>
vi.mock('../../../shri-health/results', async (importOriginal) => ({ ...(await importOriginal<typeof import('../../../shri-health/results')>()), usePatientImagingReports: () => list }))
vi.mock('../logic/imagingImages', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../logic/imagingImages')>()),
  loadImages: (images: (typeof IMAGE)[]) => Promise.resolve(images.map((image) => ({ image, src: 'blob:test-image' }))),
}))

// Synthetic study and credit: the card must show the credit of whatever picture it draws.
let analysedScans: unknown[] = []
vi.mock('../../../shri-health/scanAi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../shri-health/scanAi')>()),
  useAnalysedScans: () => [{ state: 'ready', scans: analysedScans }],
}))
vi.mock('../imaging/ScanSlices', () => ({ ScanSlices: () => <div data-testid="scan-picture" /> }))

beforeEach(() => {
  analysedScans = []
  list = { items: [REPORT], denied: false } as ReadList<ImagingReportRow>
  HTMLElement.prototype.requestFullscreen = vi.fn(() => Promise.resolve())
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  window.matchMedia = vi.fn((media: string) => ({ media, matches: false, onchange: null, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(), dispatchEvent: vi.fn() })) as unknown as typeof window.matchMedia
})
afterEach(cleanup)

function renderCard() {
  return render(
    <MemoryRouter>
      <ImagingOverviewCard patient={PATIENTS[0]!} />
    </MemoryRouter>,
  )
}

describe('ImagingOverviewCard', () => {
  it("shows an analysed scan's credit under its picture (D131)", () => {
    analysedScans = [
      {
        study: { id: 'study-1', reportId: 'rep-1', modalities: ['CT'], attribution: { text: 'Test Collection (2023)', license: 'CC BY 4.0', changes: 'converted to DICOM' } },
        analyses: [{ id: 'a-1', kind: 'bleed', status: 'completed', requestedAt: '2026-12-26T10:00:00Z', findings: {} }],
      },
    ]
    renderCard()
    expect(screen.getByTestId('scan-picture')).toBeTruthy()
    expect(screen.getByText(/Images: Test Collection \(2023\) \(CC BY 4\.0\) · converted to DICOM/)).toBeTruthy()
  })

  it('shows the image with crisp pixels, the impression and the illustrative note', async () => {
    renderCard()
    const img = await screen.findByRole('img', { name: 'Lumbar spine MRI, sagittal T2' })
    expect(img.className).toContain('[image-rendering:pixelated]')
    expect(screen.getByText('Degenerative disc disease at L4-L5.')).toBeTruthy()
    expect(screen.getByText('MR lumbar spine without contrast').className).toContain('font-semibold')
    expect(screen.getByText('Illustrative image')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('is the report viewer: the image button first, then the study, its type, who and when, and the impression', async () => {
    renderCard()
    expect(screen.getByRole('heading', { name: 'Report viewer' })).toBeTruthy()
    const button = await screen.findByRole('button', { name: 'Open MR lumbar spine without contrast in the viewer' })
    const study = screen.getByText('MR lumbar spine without contrast')
    // The image comes before the study's name in reading order.
    expect(button.compareDocumentPosition(study) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByText('MRI')).toBeTruthy()
    expect(screen.getByText(/Dev Radiologist/).className).toContain('text-sh-text-2')
    expect(screen.getByText('Degenerative disc disease at L4-L5.')).toBeTruthy()
  })

  it('reads the study type from the name only when it starts with one', () => {
    expect(studyType('CT head without contrast')).toBe('CT')
    expect(studyType('MR lumbar spine')).toBe('MRI')
    expect(studyType('XR chest 2 views')).toBe('X-ray')
    expect(studyType('Ultrasound abdomen')).toBe('Ultrasound')
    expect(studyType('Lumbar spine study')).toBeUndefined()
  })

  it('says so in one line when there is no report', () => {
    list = { items: [], denied: false } as unknown as ReadList<ImagingReportRow>
    renderCard()
    expect(screen.getByText('No imaging reports yet.')).toBeTruthy()
  })

  it('shows the result without an image when the report has none', () => {
    list = { items: [{ ...REPORT, images: [] }], denied: false } as unknown as ReadList<ImagingReportRow>
    renderCard()
    expect(screen.getByText('Degenerative disc disease at L4-L5.')).toBeTruthy()
    expect(screen.getByText('No image is attached to this report.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /in the viewer/ })).toBeNull()
  })

  it('opens the viewer from the keyboard; every tool works with Enter; full screen; nothing kept on close', async () => {
    const user = userEvent.setup()
    renderCard()
    const open = await screen.findByRole('button', { name: 'Open MR lumbar spine without contrast in the viewer' })
    open.focus()
    await user.keyboard('{Enter}')
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Findings: synthetic report text.')).toBeTruthy()
    expect(dialog.querySelector('[class*="image-rendering:pixelated"]')).not.toBeNull()

    const tools = within(dialog).getAllByRole('button').filter((b) => /\((.+)\)$/.test(b.getAttribute('aria-label') ?? '') && !(b as HTMLButtonElement).disabled)
    for (const label of ['Pan', 'Window/level', 'Zoom in', 'Zoom out', 'Fit and reset', 'Rotate 90°', 'Invert', 'Length']) {
      expect(tools.some((t) => t.getAttribute('aria-label')!.startsWith(label))).toBe(true)
    }
    for (const t of tools) {
      t.focus()
      await user.keyboard('{Enter}')
      expect(dialog.isConnected).toBe(true)
    }

    within(dialog).getByRole('button', { name: 'Full screen' }).focus()
    await user.keyboard('{Enter}')
    expect(HTMLElement.prototype.requestFullscreen).toHaveBeenCalled()

    useImaging.getState().setAnnotations('overview:rep-1', [{ id: 'm1' } as never])
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(useImaging.getState().annotations['overview:rep-1']).toEqual([])
  })
})
