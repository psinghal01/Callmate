import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchStats, triggerOutboundCall } from '../api'

describe('api client', () => {
  const origEnv = { ...process.env }

  beforeEach(() => {
    process.env.NEXT_PUBLIC_BUSINESS_ID = '11111111-1111-1111-1111-111111111111'
    process.env.NEXT_PUBLIC_API_URL = 'http://localhost:8000'
  })

  afterEach(() => {
    process.env = { ...origEnv }
    vi.restoreAllMocks()
  })

  it('throws a clear error when NEXT_PUBLIC_BUSINESS_ID is missing', () => {
    process.env.NEXT_PUBLIC_BUSINESS_ID = ''
    expect(() => fetchStats()).toThrow('NEXT_PUBLIC_BUSINESS_ID is not configured')
  })

  it('parses FastAPI detail JSON errors cleanly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 400,
        text: async () => JSON.stringify({ detail: 'Valid destination phone number is required' }),
      }),
    )
    await expect(triggerOutboundCall('123')).rejects.toThrow(
      'Valid destination phone number is required',
    )
  })

  it('routes browser requests through /api proxy without exposing INTERNAL_API_KEY', async () => {
    process.env.INTERNAL_API_KEY = 'server-secret'
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        calls_today: 1,
        calls_this_week: 2,
        calls_total: 3,
        resolution_rate: 50,
        escalated_this_week: 0,
        open_escalations: 0,
      }),
    })
    vi.stubGlobal('fetch', fetchMock)

    const stats = await fetchStats()
    expect(stats.calls_today).toBe(1)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/stats?business_id=11111111-1111-1111-1111-111111111111',
      expect.objectContaining({ headers: {} }),
    )
  })

  it('attaches X-API-Key on server-side requests when INTERNAL_API_KEY is configured', async () => {
    process.env.INTERNAL_API_KEY = 'server-key'
    vi.stubGlobal('window', undefined)
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        calls_today: 2,
        calls_this_week: 2,
        calls_total: 3,
        resolution_rate: 50,
        escalated_this_week: 0,
        open_escalations: 0,
      }),
    })
    vi.stubGlobal('fetch', fetchMock)

    const stats = await fetchStats()
    expect(stats.calls_today).toBe(2)
    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8000/api/stats?business_id=11111111-1111-1111-1111-111111111111',
      expect.objectContaining({
        headers: expect.objectContaining({ 'X-API-Key': 'server-key' }),
      }),
    )
  })
})
