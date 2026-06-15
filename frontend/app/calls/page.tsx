import Link from 'next/link'
import { fetchConversations } from '@/lib/api'
import { fmtDuration, safeFormatDate } from '@/lib/format'
import AlertBanner from '@/components/AlertBanner'
import OutboundCallForm from '@/components/OutboundCallForm'
import ScoreBadge from '@/components/ScoreBadge'
import StatusBadge from '@/components/StatusBadge'
import type { Conversation } from '@/lib/types'

export default async function CallsPage() {
  let calls: Conversation[] = []
  let loadError = ''
  try {
    calls = await fetchConversations()
  } catch (err) {
    loadError = err instanceof Error ? err.message : 'Could not load calls.'
  }

  return (
    <div className="px-8 py-8 max-w-6xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Calls</h1>

      <AlertBanner message={loadError} />

      <OutboundCallForm />

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        {!loadError && calls.length === 0 ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">No calls recorded yet.</div>
        ) : calls.length > 0 ? (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Time', 'Caller', 'Direction', 'Duration', 'Lead', 'Status', ''].map((h, i) => (
                  <th key={i} className="text-left px-6 py-3 text-xs font-medium text-slate-500">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {calls.map((c) => (
                <tr key={c.id} className="hover:bg-slate-50 transition-colors">
                  <td className="px-6 py-3 text-slate-600">
                    {safeFormatDate(c.created_at, 'dd MMM yyyy, h:mm a')}
                  </td>
                  <td className="px-6 py-3 text-slate-600">{c.caller_number ?? '—'}</td>
                  <td className="px-6 py-3 text-slate-500 capitalize text-xs">{c.direction}</td>
                  <td className="px-6 py-3 text-slate-600">{fmtDuration(c.duration_seconds)}</td>
                  <td className="px-6 py-3">
                    <ScoreBadge tier={c.lead_tier} score={c.lead_score} />
                  </td>
                  <td className="px-6 py-3">
                    <StatusBadge status={c.status} />
                  </td>
                  <td className="px-6 py-3">
                    <Link
                      href={`/calls/${c.id}`}
                      className="text-slate-400 hover:text-slate-700 text-xs font-medium"
                    >
                      View transcript →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </div>
  )
}
