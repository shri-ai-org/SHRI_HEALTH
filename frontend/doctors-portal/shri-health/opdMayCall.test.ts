import { afterEach, describe, expect, it, vi } from 'vitest'

// "Call" (with provider) is MD and APP only since Vimal's W17 amendment on #635 (15 Dec): RN and MA
// keep rooming. No network: /me and the facility list are stand-ins. Synthetic data (D12).
const me = vi.hoisted(() => ({ roles: ['MD'] as string[] }))
vi.mock('../../src/api/generated/endpoints/platform/platform', async (actual) => ({
  ...(await actual<object>()),
  getMe: vi.fn(async () => ({ status: 200, data: { user: { id: 'u1', roles: me.roles, facilityIds: ['f1'] }, permissions: [] } })),
}))
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', async (actual) => ({
  ...(await actual<object>()),
  listBookableFacilities: vi.fn(async () => ({ status: 200, data: { items: [{ id: 'f1', name: 'Test clinic', timeZone: 'America/Los_Angeles' }] } })),
}))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
})

async function mayCallFor(roles: string[]): Promise<boolean> {
  vi.stubGlobal('__SHRI_REAL_API__', true)
  me.roles = roles
  const opd = await import('./opd')
  await opd.userFacility()
  return opd.mayCall()
}

describe('who may call a patient in', () => {
  it('MD and APP may', async () => {
    expect(await mayCallFor(['MD'])).toBe(true)
    expect(await mayCallFor(['APP'])).toBe(true)
  })
  it('RN and MA may not: they keep rooming', async () => {
    expect(await mayCallFor(['RN'])).toBe(false)
    expect(await mayCallFor(['MA'])).toBe(false)
  })
})
