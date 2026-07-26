'use client'

import { useEffect, useState } from 'react'
import { fetchSettings, updateSettings } from '@/lib/api'
import type { Business } from '@/lib/types'

const TONES = ['warm, professional, calm', 'friendly and casual', 'formal and precise', 'empathetic and supportive']

export default function SettingsPage() {
  const [form, setForm] = useState<Partial<Business>>({})
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    fetchSettings().then(setForm).catch(() => setError('Could not load settings.'))
  }, [])

  const set = (key: keyof Business) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((prev) => ({ ...prev, [key]: e.target.value }))

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await updateSettings(form)
      setSaved(true)
      setTimeout(() => setSaved(false), 2500)
    } catch {
      setError('Failed to save settings.')
    }
  }

  return (
    <div className="px-8 py-8 max-w-2xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Settings</h1>

      <form onSubmit={handleSubmit} className="bg-white rounded-xl border border-slate-200 divide-y divide-slate-100">

        <Section label="Business" description="How Aria identifies your company">
          <Field label="Business name">
            <input value={form.name ?? ''} onChange={set('name')} className={input} />
          </Field>
          <Field label="Phone number" hint="The Twilio number assigned to this business">
            <input value={form.phone_number ?? ''} onChange={set('phone_number')} className={input} placeholder="+61200000000" />
          </Field>
        </Section>

        <Section label="Persona" description="How Aria presents herself on calls">
          <Field label="Assistant name">
            <input value={form.persona_name ?? ''} onChange={set('persona_name')} className={input} placeholder="Aria" />
          </Field>
          <Field label="Tone">
            <select value={form.tone ?? ''} onChange={set('tone')} className={input}>
              {TONES.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </Field>
        </Section>

        <Section label="Escalation" description="What Aria says when handing off to a human">
          <Field label="Team reference name" hint='e.g. "our team", "one of our agents", "Sarah"'>
            <input value={form.escalation_name ?? ''} onChange={set('escalation_name')} className={input} />
          </Field>
        </Section>

        <div className="px-6 py-4 flex items-center gap-4">
          <button
            type="submit"
            className="px-5 py-2 bg-slate-800 text-white text-sm font-medium rounded-lg hover:bg-slate-700 transition-colors"
          >
            Save changes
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

const input = 'w-full border border-slate-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-slate-400'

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
