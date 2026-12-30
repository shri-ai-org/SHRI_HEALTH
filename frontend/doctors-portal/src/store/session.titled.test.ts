import { describe, expect, it } from 'vitest'

import { titled } from './session'

describe('the name in the header', () => {
  it('has "Dr." for a physician only, once', () => {
    expect(titled('Rachel Bennett', ['MD'])).toBe('Dr. Rachel Bennett')
    expect(titled('Dr. Rachel Bennett', ['MD'])).toBe('Dr. Rachel Bennett')
    for (const role of ['APP', 'RN', 'MA', 'FD', 'ADM']) expect(titled('Maya Sullivan', [role])).toBe('Maya Sullivan')
  })
})
