import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, describe, expect, it } from 'vitest'

import { axeViolations } from '../../src/test/axe'
import { VisitTabs, visitTabsFor } from '../src/shri/visit/VisitTabs'

// W17 slice 3 (#635): the visit column's tabs, Note | Orders | Rx | Plan, as the WAI tabs pattern.
// Panels are stand-ins; nothing is sent. Synthetic only (D12).
afterEach(() => cleanup())

async function show(available = visitTabsFor(['MD']), panels = {}) {
  await act(async () => {
    render(createElement(VisitTabs, { available, panels }))
  })
}

describe('the visit tabs', () => {
  it('shows Note, Orders, Rx and Plan to a doctor, Note first, the others "Work in progress"', async () => {
    await show(visitTabsFor(['MD']), { note: createElement('p', null, 'The note editor') })
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Note', 'Orders', 'Rx', 'Plan'])
    expect(screen.getByRole('tab', { name: 'Note' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('tabpanel', { name: 'Note' }).textContent).toBe('The note editor')
    await act(async () => fireEvent.click(screen.getByRole('tab', { name: 'Rx' })))
    expect(screen.getByRole('tabpanel', { name: 'Rx' }).textContent).toContain('work in progress')
    expect(await axeViolations()).toEqual([])
  })

  it('moves with the arrow keys, Home and End, and keeps one tab in the Tab order', async () => {
    await show()
    const note = screen.getByRole('tab', { name: 'Note' })
    note.focus()
    await act(async () => fireEvent.keyDown(note, { key: 'ArrowRight' }))
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Orders' }))
    await act(async () => fireEvent.keyDown(document.activeElement!, { key: 'End' }))
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Plan' }))
    await act(async () => fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight' }))
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Note' }))
    await act(async () => fireEvent.keyDown(document.activeElement!, { key: 'ArrowLeft' }))
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Plan' }))
    expect(screen.getAllByRole('tab').filter((t) => t.tabIndex === 0)).toHaveLength(1)
  })

  it('keeps a hidden panel mounted, so a draft survives a tab switch', async () => {
    await show(visitTabsFor(['MD']), { note: createElement('textarea', { 'aria-label': 'Draft', defaultValue: '' }) })
    const draft = screen.getByRole('textbox', { name: 'Draft' }) as HTMLTextAreaElement
    fireEvent.change(draft, { target: { value: 'Headache for 3 days' } })
    await act(async () => fireEvent.click(screen.getByRole('tab', { name: 'Plan' })))
    await act(async () => fireEvent.click(screen.getByRole('tab', { name: 'Note' })))
    expect((screen.getByRole('textbox', { name: 'Draft' }) as HTMLTextAreaElement).value).toBe('Headache for 3 days')
  })

  it('leaves out the tabs a role may not use', async () => {
    expect(visitTabsFor(['APP'])).toEqual(['note', 'orders', 'rx', 'plan'])
    expect(visitTabsFor(['RN'])).toEqual(['note', 'plan'])
    expect(visitTabsFor(['MA'])).toEqual([])
    await show(visitTabsFor(['RN']))
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Note', 'Plan'])
    cleanup()
    await show(visitTabsFor(['MA']))
    expect(screen.queryByRole('tablist')).toBeNull()
  })
})
