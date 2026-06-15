import { describe, expect, it } from 'vitest'
import { fmtDuration, isValidPhone, safeFormatDate } from '../format'

describe('format helpers', () => {
  it('formats durations cleanly', () => {
    expect(fmtDuration(null)).toBe('—')
    expect(fmtDuration(0)).toBe('—')
    expect(fmtDuration(65)).toBe('1m 5s')
  })

  it('guards invalid dates', () => {
    expect(safeFormatDate(null, 'dd MMM')).toBe('—')
    expect(safeFormatDate('not-a-date', 'dd MMM')).toBe('—')
    expect(safeFormatDate('2026-01-15T10:30:00Z', 'yyyy')).toBe('2026')
  })

  it('validates phone numbers consistently', () => {
    expect(isValidPhone('+91 98765 43210')).toBe(true)
    expect(isValidPhone('1234567')).toBe(true)
    expect(isValidPhone('unknown')).toBe(false)
    expect(isValidPhone('abcdefg')).toBe(false)
    expect(isValidPhone('123')).toBe(false)
    expect(isValidPhone(null)).toBe(false)
  })
})
