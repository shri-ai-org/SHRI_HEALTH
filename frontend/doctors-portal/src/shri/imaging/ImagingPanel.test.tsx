import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useEffect } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { studyType } from '../../../shri-health/patientImaging'
import type { ImagingReportRow, ReadList } from '../../../shri-health/results'
import { ImagingPanel } from './ImagingPanel'

// The imaging viewer of the visit page and the Overview (Vimal, 29 Dec). Synthetic reports, opaque
// test URLs and stand-ins for the generated client; no image file is added.
const api = vi.hoisted(() => ({ studies: vi.fn(), study: vi.fn(), analyses: vi.fn(), run: vi.fn() }))
vi.mock('../../../../src/api/generated/endpoints/imaging/imaging', async (o) => ({ ...(await o<object>()), listPatientImagingStudies: api.studies, getImagingStudy: api.study }))
vi.mock('../../../../src/api/generated/endpoints/ai/ai', async (o) => ({ ...(await o<object>()), listImagingAnalyses: api.analyses }))
vi.mock('../../../shri-health/scanAi', async (o) => ({ ...(await o<object>()), scanAiOn: () => true, runScanAnalysis: api.run }))
let may = true
vi.mock('../../../shri-health/opd', async (o) => ({ ...(await o<object>()), hasPermission: () => may }))
vi.mock('./ScanSlices', async (o) => ({ ...(await o<object>()), ScanSlices: ({ overlaySeriesUid, onMeasured, jump }: { overlaySeriesUid?: string; onMeasured?: (m: unknown) => void; jump?: { slice: number } }) => {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (overlaySeriesUid) onMeasured?.(MEASURED) }, [overlaySeriesUid])
  return <><div data-testid="slices">{overlaySeriesUid ?? 'no outline'}</div>{jump && <p>jumped to {jump.slice}</p>}</>
} }))
vi.mock('../../../shri-health/kit', async (o) => ({ ...(await o<object>()), patient: () => ({ name: 'Test Patient', uhid: 'T-1', sex: 'F', age: 66, birthDate: '1960-04-12' }) }))
let list: ReadList<ImagingReportRow>
vi.mock('../../../shri-health/results', async (o) => ({ ...(await o<object>()), usePatientImagingReports: () => list }))
vi.mock('../logic/imagingImages', async (o) => ({ ...(await o<object>()), loadImages: (images: { id: string }[]) => Promise.resolve(images.map((image) => ({ image, src: 'blob:test' }))) }))

const MEASURED = { volumeMl: 37.55, areas: 2, specks: 0, largestMl: 32.5, sizeCm: [5.13, 3.24, 5.6], slices: 82, of: 166, largestSlice: 93, side: 'right', rightShare: 0.91, densityHu: 60.3 }
const IMAGE = { id: 'i1', caption: 'Lumbar spine MRI, sagittal T2', label: 'T2', contentType: 'image/png', sizeBytes: 1 }
const report = (id: string, name: string, studiedAt: string, over: object = {}) => ({ id, name, status: 'final', studiedAt, performer: 'Test Radiology', impression: `Impression of ${id}`, text: `Findings of ${id}`, images: [], ...over }) as unknown as ImagingReportRow
const study = (id: string, reportId: string, startedAt: string, over: object = {}) => ({ id, reportId, startedAt, status: 'available', modalities: ['CT'], description: 'CT head', studyInstanceUid: `1.2.${id}`, attribution: { text: 'Test Collection (2023)', license: 'CC BY 4.0', changes: 'converted to DICOM' }, ...over })
const result = (over: object = {}) => ({ id: 'a1', kind: 'bleed', status: 'succeeded', requestedAt: '2026-12-26T10:00:00Z', overlaySeriesUid: '9.9', precomputed: true, findings: { bleedVolumeMl: 37.5 }, model: { name: 'TotalSegmentator', version: '2' }, ...over })
const listed = (items: unknown[]) => ({ status: 200, data: { items } })

let patient = 0
const show = () => render(<MemoryRouter><ImagingPanel patientId={`p${++patient}`} /></MemoryRouter>)

beforeEach(() => {
  may = true
  list = { items: [], denied: false } as unknown as ReadList<ImagingReportRow>
  api.studies.mockResolvedValue(listed([]))
  api.analyses.mockResolvedValue(listed([]))
  api.study.mockImplementation(async (id: string) => ({ status: 200, data: study(id, '', '2021-06-21T00:00:00Z') }))
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
})
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals() })

describe('ImagingPanel', () => {
  it('has a tab for every report and scan, newest first, and opens the newest one with an AI result', async () => {
    list = { items: [report('r1', 'MR brain without contrast', '2024-02-27T00:00:00Z'), report('r2', 'CT head without contrast', '2021-06-21T00:00:00Z')], denied: false } as unknown as ReadList<ImagingReportRow>
    api.studies.mockResolvedValue(listed([study('s3', 'none', '2023-01-01T00:00:00Z', { description: 'CT chest' }), study('s2', 'r2', '2021-06-21T00:00:00Z')]))
    api.analyses.mockImplementation(async ({ imagingStudyId }: { imagingStudyId: string }) => listed(imagingStudyId === 's2' ? [result()] : []))
    show()
    const tabs = await screen.findAllByRole('tab')
    expect(tabs.map((t) => t.textContent)).toEqual([expect.stringContaining('MR brain'), expect.stringContaining('CT chest'), expect.stringContaining('CT head without contrast')])
    expect(tabs[2]!.getAttribute('aria-selected')).toBe('true')
    expect(await screen.findByTestId('slices')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/Test Collection|CC BY/)
    // Only the picked study is opened: the API records each viewing.
    expect(api.study.mock.calls.map((c) => c[0])).toEqual(['s2'])
    fireEvent.keyDown(screen.getByRole('tablist'), { key: 'Home' })
    expect(await screen.findByText('Impression of r1')).toBeTruthy()
    expect(screen.getByText('No image is attached to this report.')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('keeps the outline hidden until a clinician acknowledges the result (D133)', async () => {
    list = { items: [report('r2', 'CT head without contrast', '2021-06-21T00:00:00Z')], denied: false } as unknown as ReadList<ImagingReportRow>
    api.studies.mockResolvedValue(listed([study('s2', 'r2', '2021-06-21T00:00:00Z')]))
    api.analyses.mockResolvedValue(listed([result()]))
    show()
    expect((await screen.findByTestId('slices')).textContent).toBe('no outline')
    expect(screen.getByText(/Research use only, not for diagnosis/)).toBeTruthy()
    expect(screen.queryByText('Precomputed')).toBeNull()
    expect(document.body.textContent).not.toMatch(/detected|37\.5/)
    expect(screen.getByRole('button', { name: 'I understand: show the result' })).toBeTruthy()
    cleanup()
    api.analyses.mockResolvedValue(listed([result({ acknowledgedAt: '2026-12-27T00:00:00Z', acknowledgedBy: { displayName: 'Test Clinician' } })]))
    show()
    expect((await screen.findByTestId('slices')).textContent).toBe('9.9')
  })

  it('lays the report out as a hospital report, with the AI card under it and what was compared', async () => {
    const facility = { name: 'Test Imaging Center', address: { lines: ['1 Test Way'], city: 'San Jose', state: 'CA', postalCode: '95112', country: 'US' }, phone: '+14085550142' }
    const text = 'Indication: Headache.\n\nFindings: A right temporal hematoma; measured volume 20 mL.\n\nCritical result: Called at 11:52 AM.\n\nImpression: 1. Right temporal hematoma.'
    list = { items: [report('r2', 'CT head without contrast', '2021-06-21T18:30:00Z', { facility, text, impression: '1. Right temporal hematoma. 2. No fracture.', accessionNumber: 'T-21-1', orderingProvider: 'Test Orderer, MD', signedBy: 'Test Reader, MD', issuedAt: '2021-06-21T19:00:00Z' })], denied: false } as unknown as ReadList<ImagingReportRow>
    api.studies.mockResolvedValue(listed([study('s2', 'r2', '2021-06-21T00:00:00Z')]))
    api.analyses.mockResolvedValue(listed([result({ acknowledgedAt: '2026-12-27T00:00:00Z' })]))
    show()
    const paper = await screen.findByRole('article', { name: 'Radiology report' })
    for (const words of ['Test Imaging Center', '1 Test Way, San Jose, CA 95112', '(408) 555-0142', 'Apr 12, 1960', 'Female', 'T-1', 'T-21-1', 'Test Orderer, MD', 'Called at 11:52 AM.', 'Electronically signed by Test Reader, MD']) expect(paper.textContent).toContain(words)
    expect([...paper.querySelectorAll('ol li')].map((l) => l.textContent)).toEqual(['Right temporal hematoma.', 'No fracture.'])
    const card = await screen.findByRole('region', { name: 'Shri-AI Stroke Pathway' })
    await waitFor(() => expect(card.textContent).toContain('Bleed detected·Right side·37.5 mL'))
    expect(card.textContent).toContain('The largest holds 32.5 mL and measures 5.1 × 3.2 × 5.6 cm (length × width × height). 91% of the volume is on the right side and 9% on the left.')
    expect([...card.querySelectorAll('tbody tr')].map((r) => [r.textContent, r.hasAttribute('data-differs')])).toEqual([['SideRightRight', false], ['VolumeDiffers20 mL37.5 mL', true], ['SizeNot stated5.1 × 3.2 × 5.6 cm', false]])
    expect(card.textContent).toContain('Compared: side and volume only; thin bleeds can be missed. Not assessed: large vessel occlusion, midline shift, spread into the ventricles.')
    expect(card.textContent).not.toContain('No high-confidence differences')
    fireEvent.click(screen.getByRole('button', { name: /Largest slice\s*94/ }))
    expect(await screen.findByText('jumped to 93')).toBeTruthy()
    expect(paper.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('offers the analysis on a head CT without one, to a role that may run it, and never makes a result up', async () => {
    list = { items: [report('r2', 'CT head without contrast', '2021-06-21T00:00:00Z')], denied: false } as unknown as ReadList<ImagingReportRow>
    api.studies.mockResolvedValue(listed([study('s2', 'r2', '2021-06-21T00:00:00Z')]))
    api.run.mockRejectedValue(new Error('No precomputed result for this scan.'))
    show()
    expect(await screen.findByText(/No analysis has been run on this scan/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Run stroke CT analysis' }))
    expect(await screen.findByText(/The analysis was not started\. No precomputed result/)).toBeTruthy()
    cleanup()
    may = false
    show()
    await screen.findByTestId('slices')
    expect(screen.queryByRole('button', { name: 'Run stroke CT analysis' })).toBeNull()
    cleanup()
    may = true
    api.studies.mockResolvedValue(listed([study('s4', 'none', '2021-06-21T00:00:00Z', { description: 'CT chest' })]))
    show()
    await screen.findByTestId('slices')
    expect(screen.queryByRole('button', { name: 'Run stroke CT analysis' })).toBeNull()
  })

  it('offers a chest CT the lung analysis, and shows its nodules without the stroke line (D144)', async () => {
    api.studies.mockResolvedValue(listed([study('s4', 'none', '2026-02-10T00:00:00Z', { description: 'CT chest without contrast' })]))
    api.run.mockRejectedValue(new Error('This study has no lung nodule result'))
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Run lung nodule analysis' }))
    expect((await screen.findByRole('alert')).textContent).toContain('no lung nodule result')
    expect(api.run).toHaveBeenCalledWith('s4', 'lung')
    expect(screen.getByRole('region', { name: 'Shri-AI Lung Pathway' })).toBeTruthy()
    cleanup()
    const lines = [1, 2].map((n) => ({ measure: 'nodule-volume', label: `Nodule ${n}`, valueMl: 1.24, text: `Nodule ${n}: 15 mm, 1.2 mL` }))
    const lung = { id: 'a4', kind: 'lung', acknowledgedAt: '2026-12-27T00:00:00Z' }
    api.analyses.mockResolvedValue(listed([result({ ...lung, findings: { noduleCount: 3, nodules: [{ number: 1, diameterMm: 15, volumeMl: 1.24 }, { number: 2, diameterMm: 9, volumeMl: 0.4 }] }, findingsCard: { template: 'ct-lung-1', title: 'x', lines, largeVesselOcclusion: 'not-assessed', limits: [], credits: [] } })]))
    show()
    expect(await screen.findByText(/The largest is 15 mm across at its longest and 1\.2 mL in volume\. The other is 9 mm across\. The largest 2 of 3 are listed\./)).toBeTruthy()
    expect(document.body.textContent).not.toContain('Large vessel')
    expect(screen.queryByRole('button', { name: /^Run/ })).toBeNull()
    cleanup()
    api.analyses.mockResolvedValue(listed([result({ ...lung, findings: { noduleCount: 0, nodules: [] } })]))
    show()
    expect(await screen.findByText('The model outlined nothing. This does not mean there are no nodules.')).toBeTruthy()
  })

  it('shows a report’s own picture with its caption, and no label or credit', async () => {
    list = { items: [report('r5', 'MR lumbar spine without contrast', '2026-03-10T00:00:00Z', { images: [IMAGE] })], denied: false } as unknown as ReadList<ImagingReportRow>
    show()
    expect(await screen.findByText(/Lumbar spine MRI, sagittal T2/)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/Illustrative|not diagnostic|Image:/)
    expect(document.querySelector('[aria-label*="picture 1 of 1"]')?.getAttribute('aria-label')).toBe('MR lumbar spine without contrast: picture 1 of 1')
    expect(screen.getByText('Findings of r5')).toBeTruthy()
    expect(screen.queryByRole('tab')).toBeNull()
  })

  it('is one line for a patient with no imaging, and says when the scans could not be read', async () => {
    const { container } = show()
    expect(await screen.findByText('No imaging on file.')).toBeTruthy()
    expect(container.querySelector('[data-no-imaging]')).not.toBeNull()
    cleanup()
    api.studies.mockRejectedValueOnce(new Error('network')).mockResolvedValue(listed([]))
    show()
    expect(await screen.findByText(/The stored scans couldn't be loaded/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(screen.queryByText(/couldn't be loaded/)).toBeNull())
  })

  it('reads the study type from the name only when it starts with one', () => {
    expect(['CT head', 'MR lumbar spine', 'XR chest 2 views', 'Ultrasound abdomen', 'Lumbar spine study'].map(studyType)).toEqual(['CT', 'MRI', 'X-ray', 'Ultrasound', undefined])
  })
})
