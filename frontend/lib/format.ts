import { format } from 'date-fns'

export function fmtDuration(secs: number | null): string {
  if (!secs) return '—'
  const m = Math.floor(secs / 60)
  const s = secs % 60
  return `${m}m ${s}s`
}

export function safeFormatDate(value: string | null | undefined, pattern: string): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return format(date, pattern)
}

export function isValidPhone(value: string | null | undefined): boolean {
  const trimmed = (value ?? '').trim()
  if (!trimmed || trimmed.toLowerCase() === 'unknown') return false
  const digits = trimmed.replace(/\D/g, '')
  return digits.length >= 7 && /^\+?[0-9\s\-()]{7,20}$/.test(trimmed)
}
