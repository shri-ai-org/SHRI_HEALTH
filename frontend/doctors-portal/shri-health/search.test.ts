import { describe, expect, it } from 'vitest'

import { criteriaFor } from './search'

describe('criteriaFor (patient search box)', () => {
  it('sends a whole U.S. phone number as E.164, typed any common way', () => {
    expect(criteriaFor('6175550188')).toEqual({ phone: '+16175550188' })
    expect(criteriaFor('(617) 555-0188')).toEqual({ phone: '+16175550188' })
    expect(criteriaFor('+1 617.555.0188')).toEqual({ phone: '+16175550188' })
  })
  it('sends anything else, a date of birth or a part number included, as the typed text', () => {
    expect(criteriaFor('')).toBeNull()
    expect(criteriaFor('04/15/2020')).toEqual({ query: '04/15/2020' })
    expect(criteriaFor('617555')).toEqual({ query: '617555' })
    expect(criteriaFor('26175550188')).toEqual({ query: '26175550188' })
    expect(criteriaFor('0175550188')).toEqual({ query: '0175550188' })
    expect(criteriaFor('Price 6175550188')).toEqual({ query: 'Price 6175550188' })
  })
})
