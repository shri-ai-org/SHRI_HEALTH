import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PortalApiContext, type PortalApi } from './api/portalApi'
import { RecordDownload } from './RecordDownload'

// "My records" (D105): a new one-time link on every click, opened in this tab, never kept.
const URL_1 = 'https://files.example.invalid/record?sig=test'

function setup(getRecordDownloadUrl: PortalApi['getRecordDownloadUrl']) {
  const assign = vi.fn()
  vi.stubGlobal('location', { ...window.location, assign })
  render(
    <PortalApiContext.Provider value={{ getRecordDownloadUrl } as unknown as PortalApi}>
      <RecordDownload />
    </PortalApiContext.Provider>,
  )
  return assign
}

afterEach(() => vi.unstubAllGlobals())

describe('RecordDownload', () => {
  it('asks for a new link on every click and opens it at once', async () => {
    const get = vi.fn(() => Promise.resolve({ url: URL_1, expiresAt: '2026-12-27T10:00:00Z' }))
    const assign = setup(get)
    const button = screen.getByRole('button', { name: 'Download my records' })
    await userEvent.click(button)
    await userEvent.click(button)
    expect(get).toHaveBeenCalledTimes(2)
    expect(assign).toHaveBeenCalledWith(URL_1)
  })

  it('says so when the download fails, and lets the patient try again', async () => {
    const assign = setup(vi.fn(() => Promise.reject(new Error('down'))))
    await userEvent.click(screen.getByRole('button', { name: 'Download my records' }))
    expect(await screen.findByText("Couldn't download your records")).toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Download my records' })).toBeEnabled()
  })
})
