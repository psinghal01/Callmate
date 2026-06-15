'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { triggerOutboundCall } from '@/lib/api'
import { isValidPhone } from '@/lib/format'

export default function OutboundCallForm() {
  const router = useRouter()
  const [phone, setPhone] = useState('')
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null)

  const trimmed = phone.trim()
  const validPhone = isValidPhone(trimmed)

  const handleCall = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!validPhone) {
      setFeedback({ ok: false, text: 'Enter a valid destination phone number (at least 7 digits).' })
      return
    }
    setBusy(true)
    setFeedback(null)
    try {
      const res = await triggerOutboundCall(trimmed)
      setFeedback({ ok: true, text: `Outbound call started via ${res.provider} (${res.call_sid}).` })
      setPhone('')
      router.refresh()
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to start call.'
      setFeedback({ ok: false, text: message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6">
      <form onSubmit={handleCall} className="flex flex-wrap items-center gap-3">
        <input
          type="tel"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          placeholder="+919876543210"
          className="flex-1 min-w-52 text-sm border border-slate-300 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-slate-400"
        />
        <button
          type="submit"
          disabled={busy || !validPhone}
          className="px-4 py-2 bg-slate-800 text-white text-sm font-medium rounded-lg hover:bg-slate-700 disabled:opacity-50 transition-colors"
        >
          {busy ? 'Calling…' : 'Place outbound call'}
        </button>
      </form>
      {feedback && (
        <p className={`text-xs mt-2 ${feedback.ok ? 'text-emerald-600' : 'text-red-500'}`}>
          {feedback.text}
        </p>
      )}
    </div>
  )
}
