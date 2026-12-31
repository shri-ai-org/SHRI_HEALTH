import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { Component, type ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import type { ScanStudy } from '../../../shri-health/scanAi'
import { STALLED_AFTER } from './LoadState'
import { ScanSlices } from './ScanSlices'

const loadScanImages = vi.hoisted(() => vi.fn())
vi.mock('../../../shri-health/scanAi', async (original) => ({ ...(await original<object>()), loadScanImages }))

class Catch extends Component<{ children: ReactNode }, { error?: unknown }> {
  state: { error?: unknown } = {}
  static getDerivedStateFromError(error: unknown) {
    return { error }
  }
  render() {
    return this.state.error instanceof ApiError ? <p>caught {this.state.error.code}</p> : this.props.children
  }
}

const study = { id: 's', studyInstanceUid: '1.2', modalities: ['CT'] } as unknown as ScanStudy
const refuse = (status: number, code: string) => loadScanImages.mockRejectedValue(new ApiError({ type: 'about:blank', title: code, status, code }))
const show = () => render(<MemoryRouter><ScanSlices study={study} /></MemoryRouter>)

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('a scan the server refuses', () => {
  it('says the images are not available without the permission', async () => {
    refuse(403, 'permission-denied')
    show()
    expect(await screen.findByText(/There are no images you can open for this scan/)).toBeTruthy()
  })

  it('says the same when the feature is off', async () => {
    refuse(403, 'feature-disabled')
    show()
    expect(await screen.findByText(/There are no images you can open for this scan/)).toBeTruthy()
  })

  it("hands a restricted chart to the route's sealed card", async () => {
    refuse(403, 'break-glass-required')
    vi.spyOn(console, 'error').mockImplementation(() => {})
    render(<Catch><MemoryRouter><ScanSlices study={study} /></MemoryRouter></Catch>)
    expect(await screen.findByText('caught break-glass-required')).toBeTruthy()
  })

  it('says they could not be loaded when the image store is down', async () => {
    refuse(503, 'service-unavailable')
    show()
    expect(await screen.findByText(/The scan couldn’t be loaded/)).toBeTruthy()
    loadScanImages.mockClear()
    screen.getByRole('button', { name: 'Retry' }).click()
    await vi.waitFor(() => expect(loadScanImages).toHaveBeenCalledTimes(1))
  })
})

describe('a scan that takes long', () => {
  afterEach(() => vi.useRealTimers())

  it('says it is loading, then offers Retry, which ends the old reads', () => {
    vi.useFakeTimers()
    const signals: AbortSignal[] = []
    loadScanImages.mockImplementation((_s: unknown, _o: unknown, _u: unknown, signal: AbortSignal) => {
      signals.push(signal)
      return new Promise(() => {})
    })
    const { unmount } = show()
    expect(screen.getByRole('status').textContent).toBe('Loading the scan…')
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull()
    act(() => void vi.advanceTimersByTime(STALLED_AFTER))
    expect(screen.getByRole('status').textContent).toContain('taking longer than usual')
    act(() => screen.getByRole('button', { name: 'Retry' }).click())
    expect(signals.map((s) => s.aborted)).toEqual([true, false])
    unmount()
    expect(signals[1]!.aborted).toBe(true)
  })
})

describe('views of different sizes in one series', () => {
  it("draws each at its own size, never the first one's", async () => {
    const image = { seriesUid: '1', rows: 40, columns: 30, spacing: [1, 1], bits: 16, signed: false, slope: 1, intercept: 0, axial: false }
    const slices = [{ sop: 'a', frame: 1, z: 1 }, { sop: 'b', frame: 1, z: 2, shape: { rows: 44, columns: 24, spacing: [1, 1] } }]
    loadScanImages.mockResolvedValue({ image: { ...image, slices }, choices: [{ uid: '1', name: 'Views', count: 2 }] })
    show()
    const canvas = (await screen.findByRole('img', { name: 'Slice 2 of 2' })) as HTMLCanvasElement
    expect([canvas.width, canvas.height, canvas.style.aspectRatio]).toEqual([24, 44, '24 / 44'])
  })
})
