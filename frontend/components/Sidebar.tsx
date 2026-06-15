'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'

const nav = [
  { href: '/dashboard', label: 'Overview', icon: '▦' },
  { href: '/calls', label: 'Calls', icon: '☎' },
  { href: '/escalations', label: 'Escalations', icon: '⚡' },
  { href: '/knowledge', label: 'Knowledge Base', icon: '◈' },
  { href: '/evals', label: 'RAG Quality', icon: '★' },
  { href: '/settings', label: 'Settings', icon: '⚙' },
]

export default function Sidebar() {
  const path = usePathname()

  return (
    <aside className="fixed inset-y-0 left-0 w-56 bg-slate-900 flex flex-col">
      <div className="px-6 py-5 border-b border-slate-800">
        <span className="text-white font-semibold text-lg tracking-tight">Callmate</span>
        <span className="ml-1 text-slate-400 text-sm">dashboard</span>
      </div>

      <nav className="flex-1 px-3 py-4 space-y-0.5">
        {nav.map(({ href, label, icon }) => {
          const active = path.startsWith(href)
          return (
            <Link
              key={href}
              href={href}
              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                active
                  ? 'bg-slate-700 text-white'
                  : 'text-slate-400 hover:text-white hover:bg-slate-800'
              }`}
            >
              <span className="text-base">{icon}</span>
              {label}
            </Link>
          )
        })}
      </nav>

      <div className="px-6 py-4 border-t border-slate-800">
        <p className="text-xs text-slate-500">Powered by Sarvam AI</p>
      </div>
    </aside>
  )
}
