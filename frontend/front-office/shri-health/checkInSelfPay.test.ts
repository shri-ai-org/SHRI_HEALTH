import { describe, expect, it } from 'vitest'

import { ApiError } from './client'
import { needsSelfPayChoice } from './scheduling'

// The server answers 422 at /selfPay when a check-in has no insurance to use (Vimal 8146184451).
describe('needsSelfPayChoice', () => {
  it('is true only for a 422 that points at /selfPay', () => {
    const problem = (status: number, pointer?: string) => new ApiError({ type: 'about:blank', title: 'x', status, ...(pointer ? { errors: [{ pointer, detail: 'x' }] } : {}) } as never)
    expect(needsSelfPayChoice(problem(422, '/selfPay'))).toBe(true)
    expect(needsSelfPayChoice(problem(422, '/reason'))).toBe(false)
    expect(needsSelfPayChoice(problem(409, '/selfPay'))).toBe(false)
    expect(needsSelfPayChoice(new Error('x'))).toBe(false)
  })
})
