import { fetchEvals } from '@/lib/api'
import { safeFormatDate } from '@/lib/format'
import AlertBanner from '@/components/AlertBanner'
import StatCard from '@/components/StatCard'
import type { EvalItem } from '@/lib/types'

function avg(values: number[]): string {
  if (values.length === 0) return '—'
  const total = values.reduce((sum, n) => sum + n, 0)
  return `${(total / values.length).toFixed(1)} / 5`
}

export default async function EvalsPage() {
  let evals: EvalItem[] = []
  let loadError = ''
  try {
    evals = await fetchEvals(30)
  } catch (err) {
    loadError = err instanceof Error ? err.message : 'Could not load evaluations.'
  }

  return (
    <div className="px-8 py-8 max-w-6xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">RAG Quality</h1>

      <AlertBanner message={loadError} />

      <div className="grid grid-cols-3 gap-4 mb-8">
        <StatCard label="Evaluated turns" value={evals.length} />
        <StatCard label="Avg relevance" value={avg(evals.map((e) => e.relevance_score))} />
        <StatCard label="Avg groundedness" value={avg(evals.map((e) => e.groundedness_score))} />
      </div>

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        {!loadError && evals.length === 0 ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">
            No RAG evaluations recorded yet.
          </div>
        ) : evals.length > 0 ? (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Time', 'Query', 'Relevance', 'Groundedness', 'Reason'].map((h) => (
                  <th key={h} className="text-left px-6 py-3 text-xs font-medium text-slate-500">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {evals.map((ev) => (
                <tr key={ev.id} className="hover:bg-slate-50 transition-colors">
                  <td className="px-6 py-3 text-slate-500 whitespace-nowrap text-xs">
                    {safeFormatDate(ev.created_at, 'dd MMM, h:mm a')}
                  </td>
                  <td className="px-6 py-3 text-slate-800 max-w-xs truncate">{ev.query}</td>
                  <td className="px-6 py-3 font-medium text-slate-700">{ev.relevance_score}/5</td>
                  <td className="px-6 py-3 font-medium text-slate-700">{ev.groundedness_score}/5</td>
                  <td className="px-6 py-3 text-slate-500 max-w-sm truncate">{ev.reason ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </div>
  )
}
