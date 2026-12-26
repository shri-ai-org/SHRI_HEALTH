import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement, Fragment } from 'react'
import { afterEach, describe, expect, it } from 'vitest'

import { axeViolations } from '../../src/test/axe'
import { SidePanel, SidePanelProvider, useSidePanel } from '../src/shri/visit/SidePanel'

// W17 slice 4 (#635): the side panel that opens a chart item beside the visit. Items are stand-ins;
// nothing is read or sent. Synthetic only (D12).
afterEach(() => cleanup())

function Opener({ title }: { title: string }) {
  const { open } = useSidePanel()
  return createElement('button', { type: 'button', onClick: () => open({ title, content: createElement('p', null, `${title} details`) }) }, `Open ${title}`)
}

async function show() {
  await act(async () => {
    render(
      createElement(SidePanelProvider, null, createElement(Fragment, null, createElement(Opener, { title: 'A1c, Dec 1' }), createElement(Opener, { title: 'Progress note, Nov 3' }), createElement(SidePanel))),
    )
  })
}

describe('the visit side panel', () => {
  it('opens an item beside the visit, with the focus on its heading', async () => {
    await show()
    expect(screen.queryByRole('region')).toBeNull()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Open A1c, Dec 1' })))
    const panel = screen.getByRole('region', { name: 'A1c, Dec 1' })
    expect(panel.textContent).toContain('A1c, Dec 1 details')
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'A1c, Dec 1' }))
    expect(await axeViolations()).toEqual([])
  })

  it('shows one item at a time: opening another replaces it', async () => {
    await show()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Open A1c, Dec 1' })))
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Open Progress note, Nov 3' })))
    expect(screen.queryByRole('region', { name: 'A1c, Dec 1' })).toBeNull()
    expect(screen.getByRole('region', { name: 'Progress note, Nov 3' })).toBeTruthy()
  })

  it('closes with Esc or Close and gives the focus back to what opened it', async () => {
    await show()
    const opener = screen.getByRole('button', { name: 'Open A1c, Dec 1' })
    opener.focus()
    await act(async () => fireEvent.click(opener))
    await act(async () => {
      fireEvent.keyDown(screen.getByRole('heading', { name: 'A1c, Dec 1' }), { key: 'Escape' })
      await new Promise((r) => setTimeout(r, 0))
    })
    expect(screen.queryByRole('region')).toBeNull()
    expect(document.activeElement).toBe(opener)
    opener.focus()
    await act(async () => fireEvent.click(opener))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Close' }))
      await new Promise((r) => setTimeout(r, 0))
    })
    expect(screen.queryByRole('region')).toBeNull()
    expect(document.activeElement).toBe(opener)
  })
})
