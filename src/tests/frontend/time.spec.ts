import { describe, expect, it } from 'vitest'

import { formatBeijingDate, formatBeijingTime } from '../../app/frontend/src/utils/time'

describe('formatBeijingTime', () => {
  it('把 UTC 时间统一显示为北京时间', () => {
    expect(formatBeijingTime('2026-07-31T04:30:00Z')).toBe('2026-07-31 12:30:00')
  })

  it('空值和非法时间显示占位符', () => {
    expect(formatBeijingTime(null)).toBe('—')
    expect(formatBeijingTime('not-a-date')).toBe('—')
  })
})

describe('formatBeijingDate', () => {
  it('把 UTC 时间统一显示为北京时间日期', () => {
    expect(formatBeijingDate('2026-07-31T04:30:00Z')).toBe('2026-07-31')
    expect(formatBeijingDate('2026-07-30T16:30:00Z')).toBe('2026-07-31')
  })

  it('空值和非法时间显示占位符', () => {
    expect(formatBeijingDate(null)).toBe('—')
    expect(formatBeijingDate('not-a-date')).toBe('—')
  })
})
