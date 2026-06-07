export interface Business {
  id: string
  name: string
  persona_name: string
  tone: string
  escalation_name: string
  phone_number: string | null
  plan: string
  created_at: string
}

export interface Document {
  id: string
  name: string
  source_type: 'pdf' | 'url' | 'text'
  source_url: string | null
  status: 'processing' | 'ready' | 'error'
  chunk_count: number
  created_at: string
}

export interface Conversation {
  id: string
  call_sid: string
  caller_number: string | null
  status: 'active' | 'completed' | 'escalated'
  duration_seconds: number | null
  created_at: string
  ended_at: string | null
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  created_at: string
}

export interface Escalation {
  id: string
  conversation_id: string
  reason: string | null
  caller_number: string | null
  resolved: boolean
  created_at: string
}

export interface Stats {
  calls_today: number
  calls_this_week: number
  calls_total: number
  resolution_rate: number
  escalated_this_week: number
  open_escalations: number
}
