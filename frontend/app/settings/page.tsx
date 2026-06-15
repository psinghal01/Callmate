'use client'

import { useEffect, useRef, useState } from 'react'
import { fetchSettings, updateSettings } from '@/lib/api'
import type { Business } from '@/lib/types'

const DEFAULT_TONES = [
  'warm, professional, calm',
  'friendly and casual',
  'formal and precise',
  'empathetic and supportive',
]

export default function SettingsPage() {
  const [form, setForm] = useState<Partial<Business>>({})
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const savedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    fetchSettings()
      .then((data) => {
        setForm(data)
        setLoadFailed(false)
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : 'Could not load settings.')
        setLoadFailed(true)
      })
      .finally(() => setLoading(false))
    return () => {
      if (savedTimerRef.current) clearTimeout(savedTimerRef.current)
    }
  }, [])

  const set = (key: keyof Business) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((prev) => ({ ...prev, [key]: e.target.value }))

  const toneOptions = form.tone && !DEFAULT_TONES.includes(form.tone)
    ? [form.tone, ...DEFAULT_TONES]
    : DEFAULT_TONES

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    const name = (form.name ?? '').trim()
    const personaName = (form.persona_name ?? '').trim()
    const tone = (form.tone ?? '').trim()
    const escalationName = (form.escalation_name ?? '').trim()
    if (!name || !personaName || !tone || !escalationName) {
      setError('Business name, assistant name, tone, and escalation name are required.')
      return
    }
    setError('')
    setSaved(false)
    setSaving(true)
    try {
      const cleanedPhone = (form.phone_number ?? '').trim()
      await updateSettings({
        name,
        persona_name: personaName,
        tone,
        escalation_name: escalationName,
        phone_number: cleanedPhone || null,
        whatsapp_enabled: form.whatsapp_enabled,
        auto_scoring: form.auto_scoring,
      })
      setSaved(true)
      if (savedTimerRef.current) clearTimeout(savedTimerRef.current)
      savedTimerRef.current = setTimeout(() => setSaved(false), 2500)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save settings.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="px-8 py-8 max-w-2xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Settings</h1>

      <form onSubmit={handleSubmit} className="bg-white rounded-xl border border-slate-200 divide-y divide-slate-100">

        <Section label="Business" description="How Mate identifies your company">
          <Field label="Business name">
            <input value={form.name ?? ''} onChange={set('name')} disabled={loading} className={input} />
          </Field>
          <Field label="Phone number" hint="The Twilio number assigned to this business">
            <input value={form.phone_number ?? ''} onChange={set('phone_number')} disabled={loading} className={input} placeholder="+61200000000" />
          </Field>
        </Section>

        <Section label="Persona" description="How Mate presents itself on calls">
          <Field label="Assistant name">
            <input value={form.persona_name ?? ''} onChange={set('persona_name')} disabled={loading} className={input} placeholder="Mate" />
          </Field>
          <Field label="Tone">
            <select value={form.tone ?? DEFAULT_TONES[0]} onChange={set('tone')} disabled={loading} className={input}>
              {toneOptions.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </Field>
        </Section>

        <Section label="Escalation" description="What Mate says when handing off to a human">
          <Field label="Team reference name" hint='e.g. "our team", "one of our agents", "Sarah"'>
            <input value={form.escalation_name ?? ''} onChange={set('escalation_name')} disabled={loading} className={input} />
          </Field>
        </Section>

        <Section label="Automation & Integrations" description="Optional post-call features">
          <label className="flex items-center gap-3 text-sm text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={form.auto_scoring ?? true}
              disabled={loading}
              onChange={(e) => setForm((prev) => ({ ...prev, auto_scoring: e.target.checked }))}
              className="rounded border-slate-300"
            />
            <span>Automatic post-call lead scoring (Hot / Warm / Cold)</span>
          </label>
          <label className="flex items-center gap-3 text-sm text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={form.whatsapp_enabled ?? false}
              disabled={loading}
              onChange={(e) => setForm((prev) => ({ ...prev, whatsapp_enabled: e.target.checked }))}
              className="rounded border-slate-300"
            />
            <span>WhatsApp follow-up for Warm & Hot leads (requires Meta WhatsApp keys)</span>
          </label>
        </Section>

        <div className="px-6 py-4 flex items-center gap-4">
          <button
            type="submit"
            disabled={loading || loadFailed || saving}
            className="px-5 py-2 bg-slate-800 text-white text-sm font-medium rounded-lg hover:bg-slate-700 disabled:opacity-50 transition-colors"
          >
            {saving ? 'Saving…' : 'Save changes'}
          </button>
          {saved && <span className="text-sm text-emerald-600 font-medium">Saved ✓</span>}
          {error && <span className="text-sm text-red-500">{error}</span>}
        </div>
      </form>

      {form.plan && (
        <div className="mt-6 bg-white rounded-xl border border-slate-200 px-6 py-5">
          <p className="text-sm text-slate-500">Current plan</p>
          <p className="text-lg font-semibold text-slate-800 capitalize mt-0.5">{form.plan}</p>
        </div>
      )}
    </div>
  )
}

const input = 'w-full border border-slate-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-slate-400 disabled:bg-slate-50'

function Section({ label, description, children }: { label: string; description: string; children: React.ReactNode }) {
  return (
    <div className="px-6 py-5 space-y-4">
      <div className="mb-2">
        <p className="text-sm font-semibold text-slate-800">{label}</p>
        <p className="text-xs text-slate-400 mt-0.5">{description}</p>
      </div>
      {children}
    </div>
  )
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="block text-xs font-medium text-slate-600 mb-1.5">
        {label}
        {hint && <span className="font-normal text-slate-400 ml-1">— {hint}</span>}
      </label>
      {children}
    </div>
  )
}
