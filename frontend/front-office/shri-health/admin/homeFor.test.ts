import { describe, expect, it } from 'vitest'

import { homeFor } from './access'

// Live test 28 Dec: the administrator landed on the front-desk check-in list.
describe('homeFor', () => {
  it('sends an administrator to the administration screens', () => {
    expect(homeFor(['ADM'])).toBe('/admin')
  })

  it('keeps the front-desk home for front desk, MA and an administrator who is also front desk', () => {
    expect(homeFor(['FD'])).toBeNull()
    expect(homeFor(['MA'])).toBeNull()
    expect(homeFor(['ADM', 'FD'])).toBeNull()
    expect(homeFor([])).toBeNull()
  })

  it('lets an administrator open the front-desk home from the Dashboard link after the app has opened', () => {
    expect(homeFor(['ADM'], false)).toBeNull()
    expect(homeFor(['ADM'], true)).toBe('/admin')
  })
})
