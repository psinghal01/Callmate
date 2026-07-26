import { fetchMessages } from '@/lib/api'
import { format } from 'date-fns'
import Link from 'next/link'
import type { Message } from '@/lib/types'

export default async function TranscriptPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  let messages: Message[] = []

  try {
    messages = await fetchMessages(id)
  } catch {
    // backend down or not found
  }

  return (
    <div className="px-8 py-8 max-w-3xl">
      <Link href="/calls" className="text-sm text-slate-400 hover:text-slate-700 mb-6 block">
        ← Back to calls
      </Link>
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Transcript</h1>

      {messages.length === 0 ? (
        <div className="text-slate-400 text-sm">No messages found for this call.</div>
      ) : (
        <div className="space-y-4">
          {messages.map((m) => (
            <div
              key={m.id}
              className={`flex ${m.role === 'assistant' ? 'justify-start' : 'justify-end'}`}
            >
              <div
                className={`max-w-xl rounded-2xl px-4 py-3 text-sm ${
                  m.role === 'assistant'
                    ? 'bg-white border border-slate-200 text-slate-800'
                    : 'bg-slate-800 text-white'
                }`}
              >
                <p>{m.content}</p>
                <p
                  className={`text-xs mt-1 ${
                    m.role === 'assistant' ? 'text-slate-400' : 'text-slate-400'
                  }`}
                >
                  {m.role === 'assistant' ? 'Aria' : 'Caller'} ·{' '}
                  {format(new Date(m.created_at), 'h:mm:ss a')}
                </p>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
