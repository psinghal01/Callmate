import type { Business, Conversation, Document, Escalation, Message, Stats } from './types'

const BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'
const BIZ = () => process.env.NEXT_PUBLIC_BUSINESS_ID ?? ''

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: 'no-store' })
  if (!res.ok) throw new Error(`GET ${path} → ${res.status}`)
  return res.json()
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(`POST ${path} → ${res.status}`)
  return res.json()
}

async function del(path: string): Promise<void> {
  await fetch(`${BASE}${path}`, { method: 'DELETE' })
}

async function patch(path: string): Promise<void> {
  await fetch(`${BASE}${path}`, { method: 'PATCH' })
}

// Stats
export const fetchStats = (): Promise<Stats> =>
  get(`/api/stats?business_id=${BIZ()}`)

// Conversations
export const fetchConversations = (): Promise<Conversation[]> =>
  get(`/api/conversations?business_id=${BIZ()}`)

export const fetchMessages = (conversationId: string): Promise<Message[]> =>
  get(`/api/conversations/${conversationId}/messages`)

export const fetchEscalations = (): Promise<Escalation[]> =>
  get(`/api/conversations/escalations?business_id=${BIZ()}`)

export const resolveEscalation = (id: string): Promise<void> =>
  patch(`/api/conversations/escalations/${id}/resolve`)

// Knowledge base
export const fetchDocuments = (): Promise<Document[]> =>
  get(`/api/knowledge/documents?business_id=${BIZ()}`)

export const deleteDocument = (id: string): Promise<void> =>
  del(`/api/knowledge/documents/${id}`)

export const ingestUrl = (url: string) =>
  post(`/api/knowledge/url`, { business_id: BIZ(), url })

export const crawlSite = (url: string) =>
  post(`/api/knowledge/crawl`, { business_id: BIZ(), url })

export async function uploadPdf(file: File) {
  const form = new FormData()
  form.append('business_id', BIZ())
  form.append('file', file)
  const res = await fetch(`${BASE}/api/knowledge/upload`, { method: 'POST', body: form })
  if (!res.ok) throw new Error(`Upload failed: ${res.status}`)
  return res.json()
}

// Settings
export const fetchSettings = (): Promise<Business> =>
  get(`/api/settings/${BIZ()}`)

export const updateSettings = (data: Partial<Business>) =>
  fetch(`${BASE}/api/settings/${BIZ()}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
