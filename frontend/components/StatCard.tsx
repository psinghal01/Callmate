export default function StatCard({
  label,
  value,
  sub,
}: {
  label: string
  value: string | number
  sub?: string
}) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 px-6 py-5">
      <p className="text-sm text-slate-500 font-medium">{label}</p>
      <p className="text-3xl font-semibold mt-1 text-slate-900">{value}</p>
      {sub && <p className="text-xs text-slate-400 mt-1">{sub}</p>}
    </div>
  )
}
