'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { useUser } from '@clerk/nextjs'
import { formatDistanceToNow } from 'date-fns'
import {
  AlertTriangle, ArrowRight, ArrowUpRight, Brain, CheckCircle2, Code2, Lightbulb, Loader2, RotateCw, Search, Workflow,
  type LucideIcon,
} from 'lucide-react'

import { cn } from '@/lib/utils'
import { apiError, apiFetch, WORKSPACE_RESET_EVENT } from '@/lib/api'
import { useWorkspace } from '@/lib/workspace'
import { workflowsApi } from '@/lib/workflows/api'
import type { RunStatus, WorkspaceRun } from '@/lib/workflows/types'
import { ModuleHeader, MonoLabel, StatusDot, ui } from '@/components/workspace/kit'

// Shape of GET /api/py/conversations (backend/app/core/database.py _session_dict)
interface Conversation {
  id: string
  title: string
  module: string
  created_at: string
}

type Load<T> = { data: T; loading: boolean; error: string | null }

const RUNS_TO_SCAN = 50              // enough to find each workflow's latest run
const FAILED_WINDOW_DAYS = 14        // older failures stop asking for attention
const POLL_MS = 10_000               // refresh runs while any are queued or running
const PER_CARD = 5

const MODULES: { id: string; href: string; name: string; action: string; blurb: string; icon: LucideIcon }[] = [
  { id: 'research-assistant', href: '/modules/research-assistant', name: 'Research Assistant', action: 'New chat', blurb: 'Ask questions about your PDFs, docs, videos and pages', icon: Brain },
  { id: 'code-reviewer', href: '/modules/code-reviewer', name: 'Code Reviewer', action: 'New review', blurb: 'Find bugs, security and performance issues in code', icon: Code2 },
  { id: 'web-research-agent', href: '/modules/web-research-agent', name: 'Web Research', action: 'New research', blurb: 'Search the web and get a report with sources', icon: Search },
  { id: 'workflow-automation', href: '/modules/workflow-automation', name: 'Workflows', action: 'Open builder', blurb: 'Chain AI steps into pipelines that run on their own', icon: Workflow },
  { id: 'prompts', href: '/modules/prompts', name: 'Prompt Library', action: 'Open library', blurb: 'Versioned prompts you can test on several models', icon: Lightbulb },
]

const RUN_TONE: Record<RunStatus, 'idle' | 'live' | 'done' | 'error'> = {
  queued: 'live', running: 'live', succeeded: 'done', failed: 'error', cancelled: 'idle',
}

const ago = (iso: string) => formatDistanceToNow(new Date(iso), { addSuffix: true })
const runHref = (r: WorkspaceRun) => `/modules/workflow-automation?workflow=${r.workflow_id}&run=${r.id}`
const chatHref = (c: Conversation) => `/modules/${c.module}?sessionId=${encodeURIComponent(c.id)}`

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

export default function DashboardPage() {
  const { user } = useUser()
  const { current } = useWorkspace()
  const [chats, setChats] = useState<Load<Conversation[]>>({ data: [], loading: true, error: null })
  const [runs, setRuns] = useState<Load<WorkspaceRun[]>>({ data: [], loading: true, error: null })

  const loadChats = useCallback(async () => {
    setChats(s => ({ ...s, loading: true, error: null }))
    try {
      const res = await apiFetch('/api/py/conversations')
      if (!res.ok) throw new Error(await apiError(res, 'Could not load your recent work'))
      setChats({ data: await res.json(), loading: false, error: null })
    } catch (e) {
      setChats({ data: [], loading: false, error: e instanceof Error ? e.message : 'Could not load your recent work' })
    }
  }, [])

  const loadRuns = useCallback(async (quiet = false) => {
    if (!quiet) setRuns(s => ({ ...s, loading: true, error: null }))
    try {
      const { items } = await workflowsApi.recentRuns(RUNS_TO_SCAN)
      setRuns({ data: items, loading: false, error: null })
    } catch (e) {
      // A failed background refresh keeps what's on screen
      if (!quiet) setRuns({ data: [], loading: false, error: e instanceof Error ? e.message : 'Could not load workflow runs' })
    }
  }, [])

  useEffect(() => {
    loadChats()
    loadRuns()
    const reload = () => { loadChats(); loadRuns() }
    window.addEventListener(WORKSPACE_RESET_EVENT, reload)
    return () => window.removeEventListener(WORKSPACE_RESET_EVENT, reload)
  }, [loadChats, loadRuns])

  const active = useMemo(() => runs.data.filter(r => r.status === 'queued' || r.status === 'running'), [runs.data])

  // A failure needs attention only while it's still the workflow's latest run:
  // once a retry or a later run is going, the failure has been dealt with.
  const failed = useMemo(() => {
    const latest = new Map<string, WorkspaceRun>()
    for (const r of runs.data) if (!latest.has(r.workflow_id)) latest.set(r.workflow_id, r)   // newest first
    const cutoff = Date.now() - FAILED_WINDOW_DAYS * 86_400_000
    return [...latest.values()].filter(r => r.status === 'failed' && new Date(r.created_at).getTime() > cutoff)
  }, [runs.data])

  useEffect(() => {
    if (!active.length) return
    const t = setInterval(() => loadRuns(true), POLL_MS)
    return () => clearInterval(t)
  }, [active.length, loadRuns])

  const byModule = (id: string) => chats.data.filter(c => c.module === id).slice(0, PER_CARD)
  const firstName = user?.firstName || user?.fullName?.split(' ')[0]

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--ws-surface-0a0a0a)]">
      <ModuleHeader
        index="M.00"
        section="Home"
        title={`${greeting()}${firstName ? ',' : ''}`}
        accent={firstName ?? undefined}
        description={current ? `Everything happening in ${current.kind === 'personal' ? 'your personal workspace' : current.name}` : 'Everything happening in your workspace'}
      />

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-6xl space-y-10 px-6 py-8">
          {/* ─── Start something ─── */}
          <section>
            <MonoLabel index="01">Start something</MonoLabel>
            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
              {MODULES.map(m => (
                <Link
                  key={m.id}
                  href={m.href}
                  className={cn(ui.card, 'group flex flex-col p-4 transition-colors hover:border-[var(--ws-accent)]/30 hover:bg-[var(--ws-overlay)]/[0.035]')}
                >
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.03] text-gray-300 transition-colors group-hover:border-[var(--ws-accent)]/30 group-hover:text-[var(--ws-accent-soft)]">
                    <m.icon className="h-4 w-4" strokeWidth={1.75} />
                  </span>
                  <p className="mt-4 text-[14px] text-[var(--ws-ink)]">{m.name}</p>
                  <p className="mt-1 flex-1 text-[12.5px] leading-relaxed text-gray-500">{m.blurb}</p>
                  <span className="mt-4 inline-flex items-center gap-1.5 text-[12.5px] text-gray-300 transition-colors group-hover:text-[var(--ws-accent-soft)]">
                    {m.action}
                    <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                  </span>
                </Link>
              ))}
            </div>
          </section>

          {/* ─── Needs attention ─── */}
          <section>
            <div className="flex items-center justify-between">
              <MonoLabel index="02">Workflow runs to watch</MonoLabel>
              {active.length > 0 && <span className={ui.mono}>refreshing every {POLL_MS / 1000}s</span>}
            </div>
            <div className={cn(ui.card, 'mt-4 overflow-hidden')}>
              {runs.loading ? (
                <RowsSkeleton rows={2} />
              ) : runs.error ? (
                <ErrorRow message={runs.error} onRetry={() => loadRuns()} />
              ) : active.length + failed.length === 0 ? (
                <div className="flex items-center gap-3 px-4 py-4 text-[13px] text-gray-400">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400/80" />
                  {runs.data.length ? 'Nothing running and no recent failures.' : 'No workflow runs yet. Runs that fail or are still going will show up here.'}
                </div>
              ) : (
                <ul className="divide-y divide-[var(--ws-line)]/[0.05]">
                  {[...active, ...failed].map(r => (
                    <li key={r.id}>
                      <Link href={runHref(r)} className="group flex items-center gap-3 px-4 py-3 transition-colors hover:bg-[var(--ws-overlay)]/[0.03]">
                        {r.status === 'failed'
                          ? <AlertTriangle className="h-4 w-4 shrink-0 text-red-400" />
                          : <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[var(--ws-accent-soft)]" />}
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[13.5px] text-gray-100">{r.workflow_name}</p>
                          <p className={cn('truncate text-[12px]', r.status === 'failed' ? 'text-red-300/80' : 'text-gray-500')}>
                            {r.status === 'failed'
                              ? `Failed${r.error_node_id ? ` at step "${r.error_node_id}"` : ''}${r.error ? `: ${r.error}` : ''}`
                              : r.status === 'queued' ? 'Waiting to start' : 'Running'}
                          </p>
                        </div>
                        <span className="hidden shrink-0 text-[12px] text-gray-500 sm:inline">{ago(r.created_at)}</span>
                        <span className="inline-flex shrink-0 items-center gap-1 text-[12.5px] text-gray-400 group-hover:text-[var(--ws-ink)]">
                          {r.status === 'failed' ? 'Open and retry' : 'Watch'}
                          <ArrowUpRight className="h-3.5 w-3.5" />
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          {/* ─── Recent work ─── */}
          <section>
            <MonoLabel index="03">Recent work</MonoLabel>
            <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
              {MODULES.slice(0, 3).map(m => (
                <RecentCard
                  key={m.id}
                  icon={m.icon}
                  title={m.name}
                  href={m.href}
                  action={m.action}
                  loading={chats.loading}
                  error={chats.error}
                  onRetry={loadChats}
                  empty={`Nothing here yet. ${m.blurb}.`}
                  items={byModule(m.id).map(c => ({ id: c.id, href: chatHref(c), title: c.title || 'Untitled', meta: ago(c.created_at) }))}
                />
              ))}
              <RecentCard
                icon={Workflow}
                title="Workflow runs"
                href="/modules/workflow-automation"
                action="Open builder"
                loading={runs.loading}
                error={runs.error}
                onRetry={() => loadRuns()}
                empty="No runs yet. Build a workflow and run it to see its history here."
                items={runs.data.slice(0, PER_CARD).map(r => ({
                  id: r.id, href: runHref(r), title: r.workflow_name, meta: ago(r.created_at),
                  lead: <StatusDot tone={RUN_TONE[r.status]} />,
                }))}
              />
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}

function RecentCard({ icon: Icon, title, href, action, items, loading, error, onRetry, empty }: {
  icon: LucideIcon
  title: string
  href: string
  action: string
  items: { id: string; href: string; title: string; meta: string; lead?: React.ReactNode }[]
  loading: boolean
  error: string | null
  onRetry: () => void
  empty: string
}) {
  return (
    <div className={cn(ui.card, 'flex flex-col overflow-hidden')}>
      <div className="flex items-center justify-between border-b border-[var(--ws-line)]/[0.05] px-4 py-3">
        <div className="flex items-center gap-2.5 text-[13.5px] text-[var(--ws-ink)]">
          <Icon className="h-4 w-4 text-gray-400" strokeWidth={1.75} />
          {title}
        </div>
        <Link href={href} className="inline-flex items-center gap-1 text-[12.5px] text-gray-400 transition-colors hover:text-[var(--ws-accent-soft)]">
          {action}
          <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </div>
      {loading ? (
        <RowsSkeleton rows={3} />
      ) : error ? (
        <ErrorRow message={error} onRetry={onRetry} />
      ) : items.length === 0 ? (
        <p className="px-4 py-6 text-[13px] leading-relaxed text-gray-500">{empty}</p>
      ) : (
        <ul className="divide-y divide-[var(--ws-line)]/[0.04]">
          {items.map(it => (
            <li key={it.id}>
              <Link href={it.href} className="flex items-center gap-3 px-4 py-2.5 transition-colors hover:bg-[var(--ws-overlay)]/[0.03]">
                {it.lead}
                <span className="min-w-0 flex-1 truncate text-[13px] text-gray-200">{it.title}</span>
                <span className="shrink-0 text-[12px] text-gray-500">{it.meta}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function RowsSkeleton({ rows }: { rows: number }) {
  return (
    <div className="space-y-3 px-4 py-4" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-4 animate-pulse rounded bg-[var(--ws-overlay)]/[0.05]" style={{ width: `${85 - i * 15}%` }} />
      ))}
    </div>
  )
}

function ErrorRow({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex items-center justify-between gap-3 px-4 py-4 text-[13px] text-red-300/90">
      <span className="min-w-0 truncate">{message}</span>
      <button onClick={onRetry} className={ui.btnOutline}>
        <RotateCw className="h-3.5 w-3.5" />
        Retry
      </button>
    </div>
  )
}
