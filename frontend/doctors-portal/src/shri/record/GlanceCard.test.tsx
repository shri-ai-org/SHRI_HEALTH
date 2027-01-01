import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { PATIENTS } from '@/data/kit'
import type { Glance } from '../logic/glance'
import { GlanceCard, useGlance } from './GlanceCard'

// Synthetic values only (D12).
const GLANCE: Glance = {
  problems: { status: 'ok', data: { items: [], more: 0 } },
  medications: { status: 'ok', data: { items: [{ name: 'Metformin 500 mg tablet', directions: 'Take 1 tablet by mouth twice a day with meals' }, { name: 'Lisinopril 10 mg tablet' }], more: 1 } },
  allergies: { status: 'ok', data: { kind: 'listed', items: [{ substance: 'Penicillin', reaction: 'Hives' }] } },
  lastVisit: { status: 'ok', data: { at: '2026-12-01T17:30:00Z', type: 'Follow-up', clinician: 'Dev MD' } },
}

const { loads } = vi.hoisted(() => ({ loads: { n: 0 } }))
vi.mock('../logic/glance', async (importOriginal) => ({ ...(await importOriginal<typeof import('../logic/glance')>()), loadGlance: () => ((loads.n += 1), Promise.resolve(GLANCE)) }))

afterEach(cleanup)

function renderCard() {
  return render(
    <MemoryRouter>
      <GlanceCard patient={PATIENTS[0]!} />
    </MemoryRouter>,
  )
}

describe('GlanceCard look', () => {
  it('shows each medication name in bold, with its instructions on their own line', async () => {
    renderCard()
    const name = await screen.findByText('Metformin 500 mg tablet')
    expect(name.tagName).toBe('STRONG')
    expect(screen.getByText('Take 1 tablet by mouth twice a day with meals').className).toContain('block')
  })

  it('puts the allergies on the critical fill, the allergen in bold beside its reaction', async () => {
    const { container } = renderCard()
    const allergen = await screen.findByText('Penicillin')
    expect(allergen.tagName).toBe('STRONG')
    const block = container.querySelector('[data-glance="allergies"]')!
    expect(block.className).toContain('bg-sh-crit-bg')
    expect(within(block as HTMLElement).getByText('Allergies')).toBeTruthy()
    expect(within(block as HTMLElement).getByText(/Hives/)).toBeTruthy()
  })

  it('shows an empty row as a calm "None recorded" line', async () => {
    const { container } = renderCard()
    await screen.findByText('Penicillin')
    expect(within(container.querySelector('[data-glance="problems"]') as HTMLElement).getByText('None recorded')).toBeTruthy()
  })

  it('keeps the four headings in order and has no axe violations', async () => {
    const { container } = renderCard()
    await screen.findByText('Penicillin')
    expect([...container.querySelectorAll('dt')].map((d) => d.textContent)).toEqual(['Active problems', 'Current medications', 'Allergies', 'Last visit'])
    expect(await axeViolations()).toEqual([])
  })
})

describe('GlanceCard calm layout', () => {
  it('puts the four tiles straight on the page, tiles in a row the same height', async () => {
    const { container } = renderCard()
    await screen.findByText('Penicillin')
    expect(screen.getByRole('heading', { name: 'At a glance' }).className).toContain('sr-only')
    expect(container.querySelector('dl')!.className).not.toContain('items-start')
    expect(container.querySelector('[data-glance="allergies"]')!.className).not.toContain('border-l')
  })
})

// The Overview places the tiles in different sections (Minalini, 29 Dec): one read, shared.
function SplitTiles() {
  const state = useGlance(PATIENTS[0]!.id)
  return (
    <>
      <GlanceCard patient={PATIENTS[0]!} keys={['problems', 'allergies']} state={state} />
      <GlanceCard patient={PATIENTS[0]!} keys={['medications']} state={state} />
    </>
  )
}

describe('GlanceCard in groups', () => {
  it('shows only the asked tiles in each group, from one read of the chart', async () => {
    loads.n = 0
    const { container } = render(
      <MemoryRouter>
        <SplitTiles />
      </MemoryRouter>,
    )
    await screen.findByText('Penicillin')
    expect([...container.querySelectorAll('[data-glance]')].map((t) => t.getAttribute('data-glance'))).toEqual(['problems', 'allergies', 'medications'])
    expect(screen.getByRole('heading', { name: 'Active problems and Allergies' })).toBeTruthy()
    expect(loads.n).toBe(1)
  })
})
