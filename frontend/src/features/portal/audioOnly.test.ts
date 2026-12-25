import { describe, expect, it } from 'vitest'
import { cameraChanged, FALLBACK_START, qualityChanged, shouldSwitchOff, switchedOff } from './audioOnly'

describe('audio-only fallback rules', () => {
  it('switches off only a camera that is on, on Poor, once', () => {
    expect(shouldSwitchOff(FALLBACK_START, 'poor')).toBe(true)
    for (const q of ['good', 'fair', 'unknown', 'offline'] as const) expect(shouldSwitchOff(FALLBACK_START, q)).toBe(false)
    expect(shouldSwitchOff(cameraChanged(FALLBACK_START, false, 'poor'), 'poor')).toBe(false)
    expect(shouldSwitchOff(switchedOff(FALLBACK_START), 'poor')).toBe(false)
  })

  it('respects the patient turning the camera back on while still Poor, until the connection recovers', () => {
    const back = cameraChanged(switchedOff(FALLBACK_START), true, 'poor')
    expect(back).toEqual({ cameraOn: true, autoOff: false, declined: true })
    expect(shouldSwitchOff(back, 'poor')).toBe(false)
    expect(shouldSwitchOff(qualityChanged(back, 'offline'), 'poor')).toBe(false)
    expect(shouldSwitchOff(qualityChanged(back, 'good'), 'poor')).toBe(true)
  })

  it('clears the notice when the camera comes back after the connection recovered', () => {
    expect(cameraChanged(switchedOff(FALLBACK_START), true, 'good')).toEqual({ cameraOn: true, autoOff: false, declined: false })
  })
})
