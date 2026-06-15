const STATUS_STYLES: Record<string, string> = {
  completed: 'bg-emerald-100 text-emerald-700',
  ready: 'bg-emerald-100 text-emerald-700',
  escalated: 'bg-amber-100 text-amber-700',
  active: 'bg-blue-100 text-blue-700',
  processing: 'bg-blue-100 text-blue-700',
  error: 'bg-red-100 text-red-700',
}

export default function StatusBadge({ status }: { status: string }) {
  const cls = STATUS_STYLES[status] ?? 'bg-slate-100 text-slate-600'
  return <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${cls}`}>{status}</span>
}
