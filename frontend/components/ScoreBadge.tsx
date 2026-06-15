import type { Conversation } from '@/lib/types'

const TIER_STYLES: Record<NonNullable<Conversation['lead_tier']>, string> = {
  hot: 'bg-rose-100 text-rose-700',
  warm: 'bg-amber-100 text-amber-700',
  cold: 'bg-slate-100 text-slate-600',
}

export default function ScoreBadge({
  tier,
  score,
}: {
  tier: Conversation['lead_tier']
  score: number | null
}) {
  if (!tier) return <span className="text-slate-400 text-xs">—</span>
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-medium px-2 py-0.5 rounded-full capitalize ${TIER_STYLES[tier]}`}>
      {tier}
      {score !== null && <span className="opacity-75">({score})</span>}
    </span>
  )
}
