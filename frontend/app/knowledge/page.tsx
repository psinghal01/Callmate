'use client'

import { useEffect, useRef, useState } from 'react'
import { fetchDocuments, deleteDocument, ingestUrl, crawlSite, uploadPdf } from '@/lib/api'
import { safeFormatDate } from '@/lib/format'
import AlertBanner from '@/components/AlertBanner'
import StatusBadge from '@/components/StatusBadge'
import type { Document } from '@/lib/types'

const MAX_PDF_BYTES = 20 * 1024 * 1024
const POLL_ERROR_MSG = 'Could not reach backend.'

export default function KnowledgePage() {
  const [docs, setDocs] = useState<Document[]>([])
  const [loading, setLoading] = useState(true)
  const [url, setUrl] = useState('')
  const [uploading, setUploading] = useState(false)
  const [crawling, setCrawling] = useState(false)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; variant: 'error' | 'info' } | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const inFlightRef = useRef(false)
  const mountedRef = useRef(true)
  const busy = uploading || crawling

  const load = async () => {
    if (inFlightRef.current) return
    inFlightRef.current = true
    try {
      const data = await fetchDocuments()
      if (!mountedRef.current) return
      setDocs(data)
      setNotice((prev) => (prev?.text === POLL_ERROR_MSG ? null : prev))
    } catch {
      if (mountedRef.current) setNotice({ text: POLL_ERROR_MSG, variant: 'error' })
    } finally {
      inFlightRef.current = false
      if (mountedRef.current) setLoading(false)
    }
  }

  useEffect(() => {
    mountedRef.current = true
    load()
    return () => {
      mountedRef.current = false
    }
  }, [])

  // Poll while any doc is processing (survives transient errors)
  const hasProcessing = docs.some((d) => d.status === 'processing')
  useEffect(() => {
    if (!hasProcessing) return
    const id = setInterval(load, 3000)
    return () => clearInterval(id)
  }, [hasProcessing])

  const runUrlAction = async (mode: 'page' | 'crawl') => {
    const trimmed = url.trim()
    if (!trimmed) return
    try {
      const parsed = new URL(trimmed)
      if (!['http:', 'https:'].includes(parsed.protocol)) {
        setNotice({ text: 'Enter a valid http:// or https:// URL.', variant: 'error' })
        return
      }
    } catch {
      setNotice({ text: 'Enter a valid URL (e.g. https://yourwebsite.com).', variant: 'error' })
      return
    }
    setCrawling(true)
    try {
      if (mode === 'crawl') {
        await crawlSite(trimmed)
        setNotice({
          text: 'Full site crawl started — all pages will be indexed (up to 50 pages).',
          variant: 'info',
        })
      } else {
        await ingestUrl(trimmed)
        setNotice({ text: 'Single page queued for ingestion.', variant: 'info' })
      }
      setUrl('')
      await load()
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : 'Failed to process URL.',
        variant: 'error',
      })
    } finally {
      setCrawling(false)
    }
  }

  const handleUrlSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    await runUrlAction('page')
  }

  const handleCrawl = async (e: React.FormEvent) => {
    e.preventDefault()
    await runUrlAction('crawl')
  }

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const isPdf = file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')
    if (!isPdf) {
      setNotice({ text: 'Please choose a valid .pdf file.', variant: 'error' })
      e.target.value = ''
      return
    }
    if (file.size > MAX_PDF_BYTES) {
      setNotice({ text: 'File too large — max 20MB.', variant: 'error' })
      e.target.value = ''
      return
    }
    setUploading(true)
    try {
      await uploadPdf(file)
      setNotice({ text: `${file.name} queued for ingestion.`, variant: 'info' })
      await load()
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : 'Upload failed.',
        variant: 'error',
      })
    } finally {
      setUploading(false)
      e.target.value = ''
    }
  }

  const handleDelete = async (id: string, name: string) => {
    if (!confirm(`Delete "${name}"?`)) return
    setDeletingId(id)
    try {
      await deleteDocument(id)
      setDocs((prev) => prev.filter((d) => d.id !== id))
      setNotice(null)
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : `Failed to delete "${name}".`,
        variant: 'error',
      })
    } finally {
      setDeletingId(null)
    }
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
            {uploading ? 'Uploading…' : 'Click to choose a PDF'}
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

      <AlertBanner message={notice?.text ?? ''} variant={notice?.variant ?? 'info'} />

      {/* Documents table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-100">
          <h2 className="text-sm font-semibold text-slate-700">
            Documents ({docs.length})
          </h2>
        </div>

        {loading ? (
          <div className="px-6 py-12 text-center text-slate-400 text-sm">Loading…</div>
        ) : docs.length === 0 ? (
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
                    {safeFormatDate(d.created_at, 'dd MMM yyyy')}
                  </td>
                  <td className="px-6 py-3">
                    <button
                      disabled={deletingId === d.id}
                      onClick={() => handleDelete(d.id, d.name)}
                      className="text-xs text-red-400 hover:text-red-600 disabled:opacity-50 font-medium"
                    >
                      {deletingId === d.id ? 'Deleting…' : 'Delete'}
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
