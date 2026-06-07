import { fetchStats, fetchConversations } from '@/lib/api'
import { format } from 'date-fns'
import type { Conversation, Stats } from '@/lib/types'

function StatCard({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 px-6 py-5">
      <p className="text-sm text-slate-500 font-medium">{label}</p>
      <p className="text-3xl font-semibold mt-1 text-slate-900">{value}</p>
      {sub && <p className="text-xs text-slate-400 mt-1">{sub}</p>}
    </div>
  )
}

function StatusBadge({ status }: { status: Conversation['status'] }) {
  const map = {
    completed: 'bg-emerald-100 text-emerald-700',
    escalated: 'bg-amber-100 text-amber-700',
    active: 'bg-blue-100 text-blue-700',
  }
  return (
    <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${map[status]}`}>
      {status}
    </span>
  )
}

function fmtDuration(secs: number | null) {
  if (!secs) return '—'
  const m = Math.floor(secs / 60)
  const s = secs % 60
  return `${m}m ${s}s`
}

export default async function DashboardPage() {
  let stats: Stats | null = null
  let calls: Conversation[] = []

  try {
    ;[stats, calls] = await Promise.all([fetchStats(), fetchConversations()])
  } catch {
    // backend not reachable — show empty state
  }

  return (
    <div className="px-8 py-8 max-w-6xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Overview</h1>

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

        {calls.length === 0 ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">
            No calls yet. Once your Twilio number receives a call it will appear here.
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Time', 'Caller', 'Duration', 'Status'].map((h) => (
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
                    {format(new Date(c.created_at), 'dd MMM, h:mm a')}
                  </td>
                  <td className="px-6 py-3 text-slate-600">{c.caller_number ?? '—'}</td>
                  <td className="px-6 py-3 text-slate-600">{fmtDuration(c.duration_seconds)}</td>
                  <td className="px-6 py-3">
                    <StatusBadge status={c.status} />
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
