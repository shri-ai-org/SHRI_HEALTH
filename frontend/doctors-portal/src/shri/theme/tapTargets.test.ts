import { cleanup, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { Plus } from 'lucide-react'

import { Pill, RoundButton } from '../ui/primitives'

// Live test 28 Dec (dep, 390 px): Pill buttons were 28-40 px and RoundButton 34-36 px tall.
afterEach(cleanup)

describe('touch targets below 1024 px', () => {
  it('every Pill and RoundButton is at least 44 px there, whatever its size', () => {
    render(createElement(Pill, { size: 'sm' }, 'Remove'))
    render(createElement(RoundButton, { icon: Plus, size: 36, label: 'Dictate' }))
    expect(screen.getByRole('button', { name: 'Remove' }).className).toContain('max-[1023px]:min-h-[44px]')
    const round = screen.getByRole('button', { name: 'Dictate' }).className
    expect(round).toContain('max-[1023px]:min-h-[44px]')
    expect(round).toContain('max-[1023px]:min-w-[44px]')
  })
})
