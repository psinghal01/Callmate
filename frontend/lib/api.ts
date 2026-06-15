import type { Business, Conversation, Document, Escalation, EvalItem, Message, Stats } from './types'

function getBaseUrl(): string {
  if (typeof window === 'undefined') {
    return (
      process.env.INTERNAL_API_URL ||
      process.env.NEXT_PUBLIC_API_URL ||
      'http://localhost:8000'
    ).replace(/\/+$/, '')
  }
  // Browser requests go through the Next.js /api proxy so INTERNAL_API_KEY stays server-side.
  return ''
}

function requireBusinessId(): string {
  const id = process.env.NEXT_PUBLIC_BUSINESS_ID?.trim()
  if (!id) {
    throw new Error('NEXT_PUBLIC_BUSINESS_ID is not configured')
  }
  return id
}

function extractErrorMessage(raw: string): string {
  if (!raw) return ''
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown }
    if (typeof parsed.detail === 'string') return parsed.detail
  } catch {
    // non-JSON response body
  }
  return raw
}

function authHeaders(): Record<string, string> {
  if (typeof window !== 'undefined') return {}
  const key = process.env.INTERNAL_API_KEY
  return key?.trim() ? { 'X-API-Key': key.trim() } : {}
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = { ...authHeaders(), ...(init?.headers as Record<string, string> | undefined) }
  const res = await fetch(`${getBaseUrl()}${path}`, {
    cache: 'no-store',
    ...init,
    headers,
  })
  if (!res.ok) {
    const raw = await res.text().catch(() => '')
    const detail = extractErrorMessage(raw)
    throw new Error(detail || `${init?.method ?? 'GET'} ${path} failed (${res.status})`)
  }
  return res.json() as Promise<T>
}

function jsonRequest<T>(path: string, method: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
}

function encodedBusinessId(): string {
  return encodeURIComponent(requireBusinessId())
}

// Stats & Evals
export const fetchStats = (): Promise<Stats> =>
  request(`/api/stats?business_id=${encodedBusinessId()}`)

export const fetchEvals = (limit = 20): Promise<EvalItem[]> =>
  request(`/api/stats/evals?business_id=${encodedBusinessId()}&limit=${limit}`)

// Conversations & Outbound
export const fetchConversations = (limit = 50): Promise<Conversation[]> =>
  request(`/api/conversations?business_id=${encodedBusinessId()}&limit=${limit}`)

export const triggerOutboundCall = (toNumber: string): Promise<{
  conversation_id: string
  call_sid: string
  provider: string
  status: string
}> =>
  jsonRequest('/api/conversations/outbound', 'POST', {
    business_id: requireBusinessId(),
    to_number: toNumber,
  })

export const fetchMessages = (conversationId: string): Promise<Message[]> =>
  request(`/api/conversations/${encodeURIComponent(conversationId)}/messages`)

export const fetchEscalations = (): Promise<Escalation[]> =>
  request(`/api/conversations/escalations?business_id=${encodedBusinessId()}`)

export const resolveEscalation = (id: string): Promise<{ status: string }> =>
  jsonRequest(`/api/conversations/escalations/${encodeURIComponent(id)}/resolve`, 'PATCH')

// Knowledge base
export const fetchDocuments = (): Promise<Document[]> =>
  request(`/api/knowledge/documents?business_id=${encodedBusinessId()}`)

export const deleteDocument = (id: string): Promise<{ status: string }> =>
  jsonRequest(`/api/knowledge/documents/${encodeURIComponent(id)}`, 'DELETE')

export const ingestUrl = (url: string): Promise<{ status: string; message: string }> =>
  jsonRequest('/api/knowledge/url', 'POST', { business_id: requireBusinessId(), url })

export const crawlSite = (url: string): Promise<{ status: string; message: string }> =>
  jsonRequest('/api/knowledge/crawl', 'POST', { business_id: requireBusinessId(), url })

export async function uploadPdf(file: File): Promise<{ status: string; message: string }> {
  const form = new FormData()
  form.append('business_id', requireBusinessId())
  form.append('file', file)
  return request('/api/knowledge/upload', { method: 'POST', body: form })
}

// Settings
export const fetchSettings = (): Promise<Business> =>
  request(`/api/settings/${encodedBusinessId()}`)

type BusinessUpdate = Partial<
  Pick<
    Business,
    'name' | 'persona_name' | 'tone' | 'escalation_name' | 'phone_number' | 'whatsapp_enabled' | 'auto_scoring'
  >
>

export const updateSettings = (data: BusinessUpdate): Promise<{ status: string }> =>
  jsonRequest(`/api/settings/${encodedBusinessId()}`, 'PUT', data)
