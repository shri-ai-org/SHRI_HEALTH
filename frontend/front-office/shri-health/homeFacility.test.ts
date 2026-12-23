import { afterEach, describe, expect, it, vi } from 'vitest'

const listBookableFacilities = vi.fn()
vi.mock('../../src/api/generated/endpoints/scheduling/scheduling', () => ({
  listBookableFacilities: (...a: unknown[]) => listBookableFacilities(...a),
  listBookableProviders: vi.fn(),
}))

const { choicesErrors, emptyRegistration, loadHomeFacilities, toPatientCreate } = await import('./registration')

afterEach(() => listBookableFacilities.mockReset())

describe('home facility on registration (D138)', () => {
  it('is not asked for a user with one facility, and is left out of the request', async () => {
    expect(await loadHomeFacilities(['f1'])).toEqual([])
    expect(listBookableFacilities).not.toHaveBeenCalled()
    expect(toPatientCreate(emptyRegistration())).not.toHaveProperty('homeFacilityId')
  })

  it('lists only the user’s own facilities, in the user’s order', async () => {
    listBookableFacilities.mockResolvedValue({ status: 200, data: { items: [
      { id: 'f3', code: 'C', name: 'Clinic C', timeZone: 'America/Los_Angeles' },
      { id: 'f1', code: 'A', name: 'Clinic A', timeZone: 'America/Los_Angeles' },
      { id: 'f2', code: 'B', name: 'Clinic B', timeZone: 'America/Los_Angeles' },
    ] } })
    expect(await loadHomeFacilities(['f2', 'f1'])).toEqual([{ value: 'f2', label: 'Clinic B' }, { value: 'f1', label: 'Clinic A' }])
  })

  it('is required with several facilities and sent as homeFacilityId', () => {
    const f = emptyRegistration()
    expect(choicesErrors(f.choicesForm, true).homeFacility).toBe('Select Home Facility')
    expect(choicesErrors(f.choicesForm, false).homeFacility).toBeUndefined()
    f.choicesForm.homeFacility = 'f2'
    expect(choicesErrors(f.choicesForm, true).homeFacility).toBeUndefined()
    expect(toPatientCreate(f)).toMatchObject({ homeFacilityId: 'f2' })
  })
  it('throws when the facilities cannot be read, so the form can offer Retry', async () => {
    listBookableFacilities.mockResolvedValue({ status: 500, data: {} })
    await expect(loadHomeFacilities(['f1', 'f2'])).rejects.toThrow('The facilities could not be read')
  })
})
