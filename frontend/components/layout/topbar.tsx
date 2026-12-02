'use client'

import { KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { UserButton } from '@clerk/nextjs'
import { ChevronDown, Menu, MessageSquare, Search } from 'lucide-react'

import { cn } from '@/lib/utils'
import { apiFetch } from '@/lib/api'
import { Logo } from '@/components/marketing/site-chrome'
import { MODULES, SEARCH_PAGES, TOP_LINKS } from '@/components/layout/nav'

interface Conversation {
  id: string
  title: string
  module: string
}

interface Result {
  key: string
  href: string
  label: string
  hint: string
  icon: typeof Search
}

const MAX_RESULTS = 8

function isTyping(el: EventTarget | null) {
  const t = el as HTMLElement | null
  return !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)
}

/** Search box: jump to a module, page or recent chat. "/" focuses it. */
function SearchBox() {
  const router = useRouter()
  const inputRef = useRef<HTMLInputElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [chats, setChats] = useState<Conversation[] | null>(null)

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === '/' && !e.metaKey && !e.ctrlKey && !isTyping(e.target)) {
        e.preventDefault()
        inputRef.current?.focus()
      }
    }
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onDown)
    }
  }, [])

  // Chats are loaded the first time the search opens, and again after a new one is made
  useEffect(() => {
    if (!open || chats) return
    apiFetch('/api/py/conversations')
      .then(res => (res.ok ? res.json() : []))
      .then(data => setChats(Array.isArray(data) ? data : []))
      .catch(() => setChats([]))
  }, [open, chats])
  useEffect(() => {
    const reset = () => setChats(null)
    window.addEventListener('refresh-conversations', reset)
    return () => window.removeEventListener('refresh-conversations', reset)
  }, [])

  const results = useMemo<Result[]>(() => {
    const q = query.trim().toLowerCase()
    const pages: Result[] = SEARCH_PAGES.map(p => ({ key: p.href, ...p }))
    const convs: Result[] = (chats || []).map(c => ({
      key: `chat-${c.id}`,
      href: `/modules/${c.module}?sessionId=${encodeURIComponent(c.id)}`,
      label: c.title || 'Untitled',
      hint: MODULES.find(m => m.id === c.module)?.label || 'Chat',
      icon: MessageSquare,
    }))
    if (!q) return pages.slice(0, MAX_RESULTS)
    const hit = (r: Result) => r.label.toLowerCase().includes(q) || r.hint.toLowerCase().includes(q)
    return [...pages.filter(hit), ...convs.filter(hit)].slice(0, MAX_RESULTS)
  }, [query, chats])

  useEffect(() => setActive(0), [query])

  const go = (r: Result) => {
    setOpen(false)
    setQuery('')
    inputRef.current?.blur()
    router.push(r.href)
  }

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive(a => Math.min(a + 1, results.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive(a => Math.max(a - 1, 0))
    } else if (e.key === 'Enter' && results[active]) {
      e.preventDefault()
      go(results[active])
    } else if (e.key === 'Escape') {
      setOpen(false)
      inputRef.current?.blur()
    }
  }

  return (
    <div ref={boxRef} className="relative w-full max-w-[340px]">
      <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-500" />
      <input
        ref={inputRef}
        value={query}
        onChange={e => {
          setQuery(e.target.value)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
        placeholder="Search modules, pages, chats"
        aria-label="Search"
        role="combobox"
        aria-expanded={open}
        aria-controls="topbar-search-results"
        className="h-8 w-full rounded-lg border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.03] pl-8 pr-8 text-[13px] text-gray-200 outline-none transition-colors placeholder:text-gray-500 hover:border-[var(--ws-line)]/[0.14] focus:border-[var(--ws-line)]/25 focus:bg-[var(--ws-overlay)]/[0.05]"
      />
      <kbd className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded border border-[var(--ws-line)]/[0.1] px-1.5 font-mono text-[10px] text-gray-500">
        /
      </kbd>

      {open && (
        <div
          id="topbar-search-results"
          role="listbox"
          className="absolute left-0 right-0 top-10 z-[120] overflow-hidden rounded-xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)]/95 p-1 shadow-[0_20px_50px_-12px_rgba(0,0,0,0.8)] backdrop-blur-xl"
        >
          {results.length === 0 ? (
            <p className="px-3 py-3 text-[12.5px] text-gray-500">
              {chats === null && query ? 'Searching…' : 'Nothing matches.'}
            </p>
          ) : (
            results.map((r, i) => {
              const Icon = r.icon
              return (
                <button
                  key={r.key}
                  role="option"
                  aria-selected={i === active}
                  onMouseEnter={() => setActive(i)}
                  onMouseDown={e => e.preventDefault()}
                  onClick={() => go(r)}
                  className={cn(
                    'flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left',
                    i === active ? 'bg-[var(--ws-overlay)]/[0.07] text-[var(--ws-ink)]' : 'text-gray-300'
                  )}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0 text-gray-500" />
                  <span className="min-w-0 flex-1 truncate text-[13px]">{r.label}</span>
                  <span className="shrink-0 truncate text-[11.5px] text-gray-500">{r.hint}</span>
                </button>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}

/** "Modules ▾" dropdown, like OpenRouter's Models link. */
function ModulesMenu({ pathname }: { pathname: string }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const current = MODULES.some(m => pathname.startsWith(m.href))

  useEffect(() => setOpen(false), [pathname])
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: globalThis.KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen(o => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        className={cn(
          'inline-flex h-8 items-center gap-1 rounded-lg px-3 text-[13.5px] transition-colors hover:text-[var(--ws-ink)]',
          current || open ? 'text-[var(--ws-ink)]' : 'text-gray-400'
        )}
      >
        Modules
        <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', open && 'rotate-180')} />
      </button>
      {open && (
        <div
          role="menu"
          className="absolute right-0 top-10 z-[120] w-[300px] overflow-hidden rounded-xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)]/95 p-1.5 shadow-[0_20px_50px_-12px_rgba(0,0,0,0.8)] backdrop-blur-xl"
        >
          {MODULES.map(m => {
            const Icon = m.icon
            const here = pathname.startsWith(m.href)
            return (
              <Link
                key={m.id}
                href={m.href}
                role="menuitem"
                className={cn(
                  'flex items-start gap-3 rounded-lg px-2.5 py-2 transition-colors hover:bg-[var(--ws-overlay)]/[0.06]',
                  here && 'bg-[var(--ws-overlay)]/[0.04]'
                )}
              >
                <Icon className={cn('mt-0.5 h-4 w-4 shrink-0', here ? 'text-[var(--ws-accent-soft)]' : 'text-gray-400')} strokeWidth={1.75} />
                <span className="min-w-0">
                  <span className="block text-[13.5px] text-gray-100">{m.label}</span>
                  <span className="block text-[12px] text-gray-500">{m.blurb}</span>
                </span>
              </Link>
            )
          })}
        </div>
      )}
    </div>
  )
}

export default function TopBar({ onMenu }: { onMenu: () => void }) {
  const pathname = usePathname()

  return (
    <header className="relative z-[110] flex h-14 shrink-0 items-center gap-3 border-b border-[var(--ws-line)]/[0.06] bg-[var(--ws-surface-070708)] px-3 md:px-4">
      <button onClick={onMenu} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-gray-400 hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)] md:hidden" aria-label="Open menu">
        <Menu className="h-4 w-4" />
      </button>
      <Logo className="shrink-0" />
      <div className="ml-2 hidden min-w-0 flex-1 sm:block md:ml-6">
        <SearchBox />
      </div>
      <div className="flex-1 sm:hidden" />

      <nav className="hidden items-center md:flex" aria-label="Main">
        <ModulesMenu pathname={pathname} />
        {TOP_LINKS.map(l => (
          <Link
            key={l.href}
            href={l.href}
            aria-current={l.match(pathname) ? 'page' : undefined}
            className={cn(
              'inline-flex h-8 items-center rounded-lg px-3 text-[13.5px] transition-colors hover:text-[var(--ws-ink)]',
              l.match(pathname) ? 'text-[var(--ws-ink)]' : 'text-gray-400'
            )}
          >
            {l.label}
          </Link>
        ))}
      </nav>
      <div className="ml-1 flex h-8 items-center border-l border-[var(--ws-line)]/[0.08] pl-3">
        <UserButton appearance={{ elements: { avatarBox: 'h-7 w-7' } }} />
      </div>
    </header>
  )
}
