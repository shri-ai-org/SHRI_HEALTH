import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import type { ScanStudy } from '../../../shri-health/scanAi'
import { ScanSlices } from './ScanSlices'

const loadScanImages = vi.hoisted(() => vi.fn())
vi.mock('../../../shri-health/scanAi', async (original) => ({ ...(await original<object>()), loadScanImages }))

const study = { id: 's', studyInstanceUid: '1.2', modalities: ['CT'] } as unknown as ScanStudy
const refuse = (status: number, code: string) => loadScanImages.mockRejectedValue(new ApiError({ type: 'about:blank', title: code, status, code }))
const show = () => render(<MemoryRouter><ScanSlices study={study} /></MemoryRouter>)

afterEach(() => vi.restoreAllMocks())

describe('a scan the server refuses', () => {
  it('says the images are not available without the permission', async () => {
    refuse(403, 'permission-denied')
    show()
    expect(await screen.findByText("These images aren't available to you.")).toBeTruthy()
  })

  it('says they could not be loaded when the image store is down', async () => {
    refuse(503, 'service-unavailable')
    show()
    expect(await screen.findByText("The scan couldn't be loaded.")).toBeTruthy()
  })
})
