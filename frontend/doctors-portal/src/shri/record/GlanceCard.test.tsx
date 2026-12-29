import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { axeViolations } from '../../../../src/test/axe'
import { PATIENTS } from '@/data/kit'
import type { Glance } from '../logic/glance'
import { GlanceCard } from './GlanceCard'

// Synthetic values only (D12).
const GLANCE: Glance = {
  problems: { status: 'ok', data: { items: ['Type 2 diabetes mellitus', 'Essential hypertension'], more: 0 } },
  medications: { status: 'ok', data: { items: [{ name: 'Metformin 500 mg tablet', directions: 'Take 1 tablet by mouth twice a day with meals' }, { name: 'Lisinopril 10 mg tablet' }], more: 1 } },
  allergies: { status: 'ok', data: { kind: 'listed', items: [{ substance: 'Penicillin', reaction: 'Hives' }] } },
  vitals: { status: 'ok', data: { at: '2026-12-01T17:30:00Z', readings: [{ label: 'BP', value: '128/82 mmHg' }, { label: 'Pulse', value: '72 /min' }] } },
  labs: { status: 'ok', data: [] },
  lastVisit: { status: 'ok', data: { at: '2026-12-01T17:30:00Z', type: 'Follow-up', clinician: 'Dev MD' } },
}

vi.mock('../logic/glance', async (importOriginal) => ({ ...(await importOriginal<typeof import('../logic/glance')>()), loadGlance: () => Promise.resolve(GLANCE) }))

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
    expect(within(container.querySelector('[data-glance="labs"]') as HTMLElement).getByText('None recorded')).toBeTruthy()
  })

  it('keeps the six headings in order and has no axe violations', async () => {
    const { container } = renderCard()
    await screen.findByText('Penicillin')
    expect([...container.querySelectorAll('dt')].map((d) => d.textContent)).toEqual(['Active problems', 'Current medications', 'Allergies', 'Latest vitals', 'Latest abnormal results', 'Last visit'])
    expect(await axeViolations()).toEqual([])
  })
})

describe('GlanceCard calm layout', () => {
  it('puts the six tiles straight on the page, tiles in a row the same height', async () => {
    const { container } = renderCard()
    await screen.findByText('Penicillin')
    expect(screen.getByRole('heading', { name: 'At a glance' }).className).toContain('sr-only')
    expect(container.querySelector('dl')!.className).not.toContain('items-start')
    // The long medicines list takes two rows; the last visit runs full width under the tiles.
    expect(container.querySelector('[data-glance="medications"]')!.className).toContain('md:row-span-2')
    expect(container.querySelector('[data-glance="lastVisit"]')!.className).toContain('lg:col-span-3')
    expect(container.querySelector('[data-glance="allergies"]')!.className).not.toContain('border-l')
  })
})
