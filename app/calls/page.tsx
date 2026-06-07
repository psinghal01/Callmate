import Link from 'next/link'
import { fetchConversations } from '@/lib/api'
import { format } from 'date-fns'
import type { Conversation } from '@/lib/types'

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

export default async function CallsPage() {
  let calls: Conversation[] = []
  try {
    calls = await fetchConversations()
  } catch {
    // backend down
  }

  return (
    <div className="px-8 py-8 max-w-6xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Calls</h1>

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        {calls.length === 0 ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">No calls recorded yet.</div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Time', 'Caller', 'Duration', 'Status', ''].map((h, i) => (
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
                    {format(new Date(c.created_at), 'dd MMM yyyy, h:mm a')}
                  </td>
                  <td className="px-6 py-3 text-slate-600">{c.caller_number ?? '—'}</td>
                  <td className="px-6 py-3 text-slate-600">{fmtDuration(c.duration_seconds)}</td>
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
        )}
      </div>
    </div>
  )
}
