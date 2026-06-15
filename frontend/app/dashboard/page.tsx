import { fetchStats, fetchConversations } from '@/lib/api'
import { fmtDuration, safeFormatDate } from '@/lib/format'
import AlertBanner from '@/components/AlertBanner'
import ScoreBadge from '@/components/ScoreBadge'
import StatCard from '@/components/StatCard'
import StatusBadge from '@/components/StatusBadge'
import type { Conversation, Stats } from '@/lib/types'

export default async function DashboardPage() {
  let stats: Stats | null = null
  let calls: Conversation[] = []
  let loadError = ''

  try {
    ;[stats, calls] = await Promise.all([fetchStats(), fetchConversations()])
  } catch (err) {
    loadError = err instanceof Error ? err.message : 'Could not load dashboard data.'
  }

  return (
    <div className="px-8 py-8 max-w-6xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Overview</h1>

      <AlertBanner message={loadError} />

      <div className="grid grid-cols-3 gap-4 mb-8">
        <StatCard label="Calls today" value={stats?.calls_today ?? '—'} />
        <StatCard
          label="Resolution rate"
          value={stats ? `${stats.resolution_rate}%` : '—'}
          sub="last 7 days"
        />
        <StatCard
          label="Open escalations"
          value={stats?.open_escalations ?? '—'}
          sub={stats?.escalated_this_week ? `${stats.escalated_this_week} escalated this week` : undefined}
        />
      </div>

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-100">
          <h2 className="text-sm font-semibold text-slate-700">Recent Calls</h2>
        </div>

        {!loadError && calls.length === 0 ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">
            No calls yet. Inbound and outbound calls will appear here.
          </div>
        ) : calls.length > 0 ? (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Time', 'Caller', 'Duration', 'Lead', 'Status'].map((h) => (
                  <th key={h} className="text-left px-6 py-3 text-xs font-medium text-slate-500">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {calls.slice(0, 20).map((c) => (
                <tr key={c.id} className="hover:bg-slate-50 transition-colors">
                  <td className="px-6 py-3 text-slate-600">
                    {safeFormatDate(c.created_at, 'dd MMM, h:mm a')}
                  </td>
                  <td className="px-6 py-3 text-slate-600">{c.caller_number ?? '—'}</td>
                  <td className="px-6 py-3 text-slate-600">{fmtDuration(c.duration_seconds)}</td>
                  <td className="px-6 py-3">
                    <ScoreBadge tier={c.lead_tier} score={c.lead_score} />
                  </td>
                  <td className="px-6 py-3">
                    <StatusBadge status={c.status} />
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
