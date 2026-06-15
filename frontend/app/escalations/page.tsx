'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { fetchEscalations, resolveEscalation, triggerOutboundCall } from '@/lib/api'
import { isValidPhone, safeFormatDate } from '@/lib/format'
import AlertBanner from '@/components/AlertBanner'
import type { Escalation } from '@/lib/types'

export default function EscalationsPage() {
  const [items, setItems] = useState<Escalation[]>([])
  const [loading, setLoading] = useState(true)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; variant: 'error' | 'info' } | null>(null)

  const load = async () => {
    try {
      setItems(await fetchEscalations())
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : 'Could not load escalations.',
        variant: 'error',
      })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const handleResolve = async (id: string) => {
    setBusyId(id)
    try {
      await resolveEscalation(id)
      setItems((prev) => prev.filter((item) => item.id !== id))
      setNotice({ text: 'Escalation marked as resolved.', variant: 'info' })
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : 'Failed to resolve escalation.',
        variant: 'error',
      })
    } finally {
      setBusyId(null)
    }
  }

  const handleCallback = async (id: string, phone: string | null) => {
    if (!isValidPhone(phone) || !phone) return
    setBusyId(id)
    try {
      const res = await triggerOutboundCall(phone)
      setNotice({ text: `Outbound callback started (${res.call_sid}).`, variant: 'info' })
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : 'Callback failed.',
        variant: 'error',
      })
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="px-8 py-8 max-w-6xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Escalations Queue</h1>

      <AlertBanner message={notice?.text ?? ''} variant={notice?.variant ?? 'info'} />

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        {loading ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">Loading…</div>
        ) : items.length === 0 ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">
            No open escalations right now.
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Time', 'Caller', 'Reason', 'Actions'].map((h) => (
                  <th key={h} className="text-left px-6 py-3 text-xs font-medium text-slate-500">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((item) => (
                <tr key={item.id} className="hover:bg-slate-50 transition-colors">
                  <td className="px-6 py-3 text-slate-600 whitespace-nowrap">
                    {safeFormatDate(item.created_at, 'dd MMM, h:mm a')}
                  </td>
                  <td className="px-6 py-3 text-slate-700 font-medium">
                    {item.caller_number ?? '—'}
                  </td>
                  <td className="px-6 py-3 text-slate-600 max-w-md truncate">
                    {item.reason ?? 'Caller requested human agent'}
                  </td>
                  <td className="px-6 py-3 flex items-center gap-3">
                    <Link
                      href={`/calls/${item.conversation_id}`}
                      className="text-xs text-slate-500 hover:text-slate-800 font-medium"
                    >
                      Transcript
                    </Link>
                    {isValidPhone(item.caller_number) && (
                      <button
                        disabled={busyId === item.id}
                        onClick={() => handleCallback(item.id, item.caller_number)}
                        className="text-xs text-blue-600 hover:text-blue-800 disabled:opacity-50 font-medium"
                      >
                        Call back
                      </button>
                    )}
                    <button
                      disabled={busyId === item.id}
                      onClick={() => handleResolve(item.id)}
                      className="text-xs text-emerald-600 hover:text-emerald-800 disabled:opacity-50 font-medium"
                    >
                      Resolve
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
