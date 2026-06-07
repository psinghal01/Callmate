'use client'

import { useEffect, useRef, useState } from 'react'
import { fetchDocuments, deleteDocument, ingestUrl, crawlSite, uploadPdf } from '@/lib/api'
import { format } from 'date-fns'
import type { Document } from '@/lib/types'

function StatusBadge({ status }: { status: Document['status'] }) {
  const map = {
    ready: 'bg-emerald-100 text-emerald-700',
    processing: 'bg-blue-100 text-blue-700',
    error: 'bg-red-100 text-red-700',
  }
  return (
    <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${map[status]}`}>
      {status}
    </span>
  )
}

export default function KnowledgePage() {
  const [docs, setDocs] = useState<Document[]>([])
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)

  const load = async () => {
    try {
      setDocs(await fetchDocuments())
    } catch {
      setMsg('Could not reach backend.')
    }
  }

  useEffect(() => { load() }, [])

  // Poll while any doc is processing
  useEffect(() => {
    const processing = docs.some((d) => d.status === 'processing')
    if (!processing) return
    const t = setTimeout(load, 3000)
    return () => clearTimeout(t)
  }, [docs])

  const handleUrlSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!url.trim()) return
    setBusy(true)
    try {
      await ingestUrl(url.trim())
      setUrl('')
      setMsg('Single page queued for ingestion.')
      await load()
    } catch {
      setMsg('Failed to ingest URL.')
    } finally {
      setBusy(false)
    }
  }

  const handleCrawl = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!url.trim()) return
    setBusy(true)
    try {
      await crawlSite(url.trim())
      setUrl('')
      setMsg('Full site crawl started — all pages will be indexed (up to 50 pages).')
      await load()
    } catch {
      setMsg('Failed to start crawl.')
    } finally {
      setBusy(false)
    }
  }

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setBusy(true)
    try {
      await uploadPdf(file)
      setMsg(`${file.name} queued for ingestion.`)
      await load()
    } catch {
      setMsg('Upload failed.')
    } finally {
      setBusy(false)
      e.target.value = ''
    }
  }

  const handleDelete = async (id: string, name: string) => {
    if (!confirm(`Delete "${name}"?`)) return
    await deleteDocument(id)
    setDocs((prev) => prev.filter((d) => d.id !== id))
  }

  return (
    <div className="px-8 py-8 max-w-5xl">
      <h1 className="text-2xl font-semibold text-slate-900 mb-6">Knowledge Base</h1>

      {/* Upload controls */}
      <div className="grid grid-cols-2 gap-4 mb-8">
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="text-sm font-semibold text-slate-700 mb-3">Upload PDF</h2>
          <input
            ref={fileRef}
            type="file"
            accept=".pdf"
            onChange={handleFileChange}
            className="hidden"
          />
          <button
            onClick={() => fileRef.current?.click()}
            disabled={busy}
            className="w-full py-2.5 rounded-lg border-2 border-dashed border-slate-300 text-sm text-slate-500 hover:border-slate-400 hover:text-slate-700 transition-colors disabled:opacity-50"
          >
            {busy ? 'Uploading…' : 'Click to choose a PDF'}
          </button>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="text-sm font-semibold text-slate-700 mb-3">Ingest URL</h2>
          <form onSubmit={handleUrlSubmit} className="flex gap-2 mb-2">
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://yourwebsite.com"
              className="flex-1 text-sm border border-slate-300 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-slate-400"
            />
            <button
              type="submit"
              disabled={busy || !url.trim()}
              className="px-3 py-2 border border-slate-300 text-slate-700 text-sm rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors"
            >
              Page only
            </button>
            <button
              type="button"
              onClick={handleCrawl}
              disabled={busy || !url.trim()}
              className="px-3 py-2 bg-slate-800 text-white text-sm rounded-lg hover:bg-slate-700 disabled:opacity-50 transition-colors"
            >
              Crawl whole site
            </button>
          </form>
          <p className="text-xs text-slate-400">Crawl indexes all pages on the same domain automatically</p>
        </div>
      </div>

      {msg && (
        <div className="mb-4 text-sm text-slate-600 bg-slate-100 rounded-lg px-4 py-2">
          {msg}
        </div>
      )}

      {/* Documents table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-100">
          <h2 className="text-sm font-semibold text-slate-700">
            Documents ({docs.length})
          </h2>
        </div>

        {docs.length === 0 ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">
            No documents yet. Upload a PDF or add a URL to get started.
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Name', 'Type', 'Chunks', 'Status', 'Added', ''].map((h, i) => (
                  <th key={i} className="text-left px-6 py-3 text-xs font-medium text-slate-500">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {docs.map((d) => (
                <tr key={d.id} className="hover:bg-slate-50 transition-colors">
                  <td className="px-6 py-3 text-slate-800 font-medium max-w-xs truncate">
                    {d.name}
                  </td>
                  <td className="px-6 py-3 text-slate-500 capitalize">{d.source_type}</td>
                  <td className="px-6 py-3 text-slate-500">
                    {d.status === 'ready' ? d.chunk_count : '—'}
                  </td>
                  <td className="px-6 py-3">
                    <StatusBadge status={d.status} />
                  </td>
                  <td className="px-6 py-3 text-slate-400 text-xs">
                    {format(new Date(d.created_at), 'dd MMM yyyy')}
                  </td>
                  <td className="px-6 py-3">
                    <button
                      onClick={() => handleDelete(d.id, d.name)}
                      className="text-xs text-red-400 hover:text-red-600 font-medium"
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
