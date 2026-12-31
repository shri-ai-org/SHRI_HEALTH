import { afterEach, describe, expect, it, vi } from 'vitest'

import { indiaServicesOn, inpatientsOn } from './indiaFeatures'

// Vimal 8146244042: the India-era features stay behind switches that are off.
afterEach(() => {
  vi.unstubAllEnvs()
  vi.resetModules()
})

describe('India-era switches', () => {
  it('are off unless set to "on"', () => {
    expect(inpatientsOn({})).toBe(false)
    expect(indiaServicesOn({})).toBe(false)
    expect(inpatientsOn({ VITE_FEATURE_INPATIENTS: 'true' })).toBe(false)
    expect(inpatientsOn({ VITE_FEATURE_INPATIENTS: 'on' })).toBe(true)
    expect(indiaServicesOn({ VITE_FEATURE_INDIA_SERVICES: 'on' })).toBe(true)
  })

  it('leave no Admit or Discharge flow to open from an address while off', async () => {
    vi.stubEnv('VITE_FEATURE_INPATIENTS', '')
    const { FLOWS } = await import('../src/flows/registry')
    expect(FLOWS.admit).toBeUndefined()
    expect(FLOWS.discharge).toBeUndefined()
    expect(FLOWS.schedule).toBeDefined()
  }, 20_000) // it loads every flow, which takes seconds on a busy machine
})
