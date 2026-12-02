'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { Archive, Copy, History, Loader2, Pencil, Plus, RefreshCw, Search, Workflow, X } from 'lucide-react'
import { ModuleHeader, ui } from '@/components/workspace/kit'
import { workflowsApi } from '@/lib/workflows/api'
import type { WorkflowSummary } from '@/lib/workflows/types'
import { cn } from '@/lib/utils'

const BASE = '/modules/workflow-automation'
type Filter = 'all' | WorkflowSummary['status']
type Action = { kind: 'rename' | 'duplicate' | 'archive'; workflow: WorkflowSummary }
const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All workflows' }, { id: 'active', label: 'Active' },
  { id: 'draft', label: 'Drafts' }, { id: 'archived', label: 'Archived' },
]
const RUN_LABELS = { queued: 'Queued', running: 'Running', succeeded: 'Succeeded', failed: 'Failed', cancelled: 'Cancelled' }
const dateLabel = (value: string) => new Date(value).toLocaleString(undefined, {
  month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit',
})

export default function WorkflowLibrary() {
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([])
  const [canEdit, setCanEdit] = useState(false)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [sort, setSort] = useState('updated')
  const [action, setAction] = useState<Action | null>(null)

  const refresh = useCallback(async () => {
    setRefreshing(true)
    try {
      const [current, archived] = await Promise.all([workflowsApi.list(), workflowsApi.list('archived')])
      setWorkflows([...current.items, ...archived.items])
      setCanEdit(current.can_edit)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load workflows. Please try again.')
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => { void refresh() }, [refresh])

  const counts = useMemo(() => ({
    all: workflows.filter(w => w.status !== 'archived').length,
    active: workflows.filter(w => w.status === 'active').length,
    draft: workflows.filter(w => w.status === 'draft').length,
    archived: workflows.filter(w => w.status === 'archived').length,
  }), [workflows])
  const visible = useMemo(() => {
    const search = query.trim().toLocaleLowerCase()
    return workflows.filter(w => (filter === 'all' ? w.status !== 'archived' : w.status === filter)
      && `${w.name} ${w.description}`.toLocaleLowerCase().includes(search))
      .sort((a, b) => sort === 'name' ? a.name.localeCompare(b.name)
        : sort === 'run' ? Date.parse(b.last_run_at ?? '1970-01-01') - Date.parse(a.last_run_at ?? '1970-01-01')
          : Date.parse(b.updated_at) - Date.parse(a.updated_at))
  }, [workflows, query, filter, sort])

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--ws-surface-0a0a0a)]">
      <ModuleHeader index="M.05" section="Automation" title="All" accent="workflows"
        description="Find a workflow, check its latest run, and pick up where you left off."
        actions={canEdit && <Link href={`${BASE}?new=1`} className={ui.btnPrimary}><Plus className="h-4 w-4" /> New workflow</Link>}
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6">
        <div className="mx-auto max-w-7xl space-y-5">
          <div className="flex flex-wrap gap-2" aria-label="Filter workflows by status">
            {FILTERS.map(f => <button key={f.id} onClick={() => setFilter(f.id)} aria-pressed={filter === f.id}
              className={cn('flex items-center gap-2 rounded-full border px-4 py-2 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ws-accent-soft)]',
                filter === f.id ? 'border-[var(--ws-accent-soft)]/40 bg-[var(--ws-accent-soft)]/10 text-[var(--ws-accent-soft)]' : 'border-[var(--ws-line)]/10 text-gray-400 hover:bg-[var(--ws-overlay)]/5 hover:text-[var(--ws-ink)]')}>
              {f.label}<span className="rounded-full bg-[var(--ws-overlay)]/5 px-2 text-sm">{loading ? '–' : counts[f.id]}</span>
            </button>)}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative min-w-0 flex-1 basis-64">
              <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-gray-500" />
              <input type="search" value={query} onChange={e => setQuery(e.target.value)} aria-label="Search workflows"
                placeholder="Search workflows by name or description"
                className="w-full rounded-xl border border-[var(--ws-line)]/10 bg-[var(--ws-overlay)]/[0.03] py-2.5 pl-10 pr-3 text-sm text-[var(--ws-ink)] outline-none focus:border-[var(--ws-accent-soft)]/60" />
            </div>
            <label className="flex items-center gap-2 text-sm text-gray-400">Sort by
              <select value={sort} onChange={e => setSort(e.target.value)} className="rounded-lg border border-[var(--ws-line)]/10 bg-[var(--ws-surface-181a1f)] px-3 py-2.5 text-sm text-gray-200">
                <option value="updated">Last updated</option><option value="name">Name</option><option value="run">Latest run</option>
              </select>
            </label>
            <button onClick={() => void refresh()} disabled={refreshing} className={ui.btnOutline} aria-label="Refresh workflows">
              <RefreshCw className={cn('h-4 w-4', refreshing && 'animate-spin')} /> Refresh
            </button>
          </div>
          {notice && <div role="status" className="flex items-center justify-between gap-3 rounded-xl border border-emerald-400/20 bg-emerald-400/5 p-3 text-sm text-emerald-200">
            {notice}<button aria-label="Dismiss message" onClick={() => setNotice(null)} className={ui.iconBtn}><X className="h-4 w-4" /></button>
          </div>}
          {error && <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-400/25 bg-red-400/5 p-4 text-sm text-red-200">
            <span>{error}{workflows.length > 0 && ' Showing the last loaded workflows.'}</span>
            <button onClick={() => void refresh()} disabled={refreshing} className={ui.btnOutline}>Try again</button>
          </div>}
          {loading ? <div role="status" className="flex justify-center gap-3 py-20 text-gray-400"><Loader2 className="h-5 w-5 animate-spin" /> Loading workflows…</div>
            : !error && visible.length === 0 ? <div className="rounded-2xl border border-dashed border-[var(--ws-line)]/15 px-6 py-16 text-center">
              <Workflow className="mx-auto mb-4 h-8 w-8 text-[var(--ws-accent-soft)]" />
              <h2 className="text-xl text-[var(--ws-ink)]">{query ? 'No matching workflows' : filter === 'archived' ? 'No archived workflows' : counts.all === 0 ? 'Create your first workflow' : `No ${filter === 'all' ? '' : filter} workflows yet`}</h2>
              <p className="mx-auto mt-2 max-w-md text-base text-gray-400">{query ? 'Try another name or clear your search.' : filter === 'archived' ? 'Workflows you archive will appear here. Their run history is retained.' : 'Build an automation and return here to manage it and check its runs.'}</p>
              <div className="mt-6 flex justify-center gap-3">
                {query ? <button onClick={() => setQuery('')} className={ui.btnOutline}>Clear search</button>
                  : canEdit && filter !== 'archived' && <Link href={`${BASE}?new=1`} className={ui.btnPrimary}><Plus className="h-4 w-4" /> New workflow</Link>}
              </div>
            </div> : <>
              <p className="text-sm text-gray-400" role="status">{visible.length} {visible.length === 1 ? 'workflow' : 'workflows'}{filter === 'archived' ? ' archived' : ' in this view'}</p>
              <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">
                {visible.map(w => <article key={w.id} className="flex min-w-0 flex-col rounded-2xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111316)] p-5 transition-colors hover:border-[var(--ws-line)]/20">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-start gap-3">
                      <div className="rounded-xl border border-[var(--ws-accent-soft)]/15 bg-[var(--ws-accent-soft)]/5 p-2.5"><Workflow className="h-5 w-5 text-[var(--ws-accent-soft)]" /></div>
                      <div className="min-w-0"><h2 className="break-words text-base font-medium text-[var(--ws-ink)]">
                        {w.status === 'archived' ? w.name : <Link href={`${BASE}?workflow=${w.id}`} className="hover:text-[var(--ws-accent-soft)] hover:underline">{w.name}</Link>}
                      </h2><p className="mt-1 text-sm text-gray-400">{w.node_count ?? 0} steps{w.published_version ? ` · Version ${w.published_version}` : ' · Unpublished'}</p></div>
                    </div>
                    <span className={cn('shrink-0 rounded-full px-2.5 py-1 text-sm capitalize', w.status === 'active' ? 'bg-emerald-400/10 text-emerald-300' : w.status === 'draft' ? 'bg-amber-400/10 text-amber-200' : 'bg-[var(--ws-overlay)]/5 text-gray-400')}>{w.status}</span>
                  </div>
                  {w.description && <p className="mt-4 line-clamp-2 text-sm leading-relaxed text-gray-400">{w.description}</p>}
                  <dl className="my-5 space-y-2 border-t border-[var(--ws-line)]/[0.06] pt-4 text-sm">
                    <div className="flex flex-wrap justify-between gap-x-3 gap-y-1"><dt className="text-gray-400">Updated</dt><dd className="text-gray-300"><time dateTime={w.updated_at}>{dateLabel(w.updated_at)}</time></dd></div>
                    <div className="flex flex-wrap justify-between gap-x-3 gap-y-1"><dt className="text-gray-400">Latest run</dt><dd className={cn(w.last_run_status === 'failed' ? 'text-red-300' : w.last_run_status === 'succeeded' ? 'text-emerald-300' : 'text-gray-300')}>
                      {w.last_run_status ? RUN_LABELS[w.last_run_status] : 'Not run yet'}
                    </dd></div>
                    {w.last_run_at && <div className="text-right text-sm text-gray-500"><time dateTime={w.last_run_at}>{dateLabel(w.last_run_at)}</time></div>}
                  </dl>
                  <div className="mt-auto flex flex-wrap items-center gap-2">
                    {w.status === 'archived' ? <p className="text-sm text-gray-500">Archived · triggers disabled</p> : <>
                      <Link href={`${BASE}?workflow=${w.id}`} className={ui.btnOutline}>Open workflow</Link>
                      <Link href={`${BASE}?workflow=${w.id}&panel=run`} className={ui.btnOutline}><History className="h-4 w-4" /> Run & history</Link>
                      {canEdit && w.can_edit && <div className="ml-auto flex items-center gap-1">
                        <button onClick={() => setAction({ kind: 'rename', workflow: w })} className={ui.iconBtn} title="Rename" aria-label={`Rename ${w.name}`}><Pencil className="h-4 w-4" /></button>
                        <button onClick={() => setAction({ kind: 'duplicate', workflow: w })} className={ui.iconBtn} title="Duplicate" aria-label={`Duplicate ${w.name}`}><Copy className="h-4 w-4" /></button>
                        <button onClick={() => setAction({ kind: 'archive', workflow: w })} className={ui.iconBtn} title="Archive" aria-label={`Archive ${w.name}`}><Archive className="h-4 w-4" /></button>
                      </div>}
                    </>}
                  </div>
                </article>)}
              </div>
            </>}
        </div>
      </div>
      {action && <WorkflowActionDialog action={action} onClose={() => setAction(null)} onDone={message => {
        setAction(null)
        setNotice(message)
        void refresh()
      }} />}
    </div>
  )
}

function WorkflowActionDialog({ action, onClose, onDone }: { action: Action; onClose: () => void; onDone: (message: string) => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const [name, setName] = useState(action.kind === 'duplicate' ? `${action.workflow.name.slice(0, 110)} (copy)` : action.workflow.name)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const title = action.kind === 'archive' ? 'Archive workflow' : action.kind === 'duplicate' ? 'Duplicate workflow' : 'Rename workflow'
  useEffect(() => { ref.current?.showModal() }, [])

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (pending) return
    setPending(true)
    setError(null)
    try {
      const w = action.workflow
      if (action.kind === 'archive') {
        await workflowsApi.archive(w.id)
        onDone(`“${w.name}” archived. Find it in the Archived tab.`)
      } else if (action.kind === 'rename') {
        await workflowsApi.save(w.id, { name: name.trim(), updated_at: w.updated_at })
        onDone('Workflow renamed.')
      } else {
        const original = await workflowsApi.get(w.id)
        await workflowsApi.create(name.trim(), original.definition)
        onDone(`“${name.trim()}” created as a draft.`)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not update the workflow. Please try again.')
      setPending(false)
    }
  }

  return <dialog ref={ref} onCancel={e => { if (pending) e.preventDefault(); else onClose() }} aria-labelledby="workflow-action-title" aria-describedby="workflow-action-description"
    className="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-[var(--ws-line)]/15 bg-[var(--ws-surface-181a1f)] p-6 text-[var(--ws-ink)] shadow-2xl backdrop:bg-black/70">
    <form onSubmit={submit}>
      <h2 id="workflow-action-title" className="text-xl font-medium">{title}</h2>
      <p id="workflow-action-description" className="mt-2 text-sm leading-relaxed text-gray-400">{action.kind === 'archive'
        ? `“${action.workflow.name}” will move to Archived. Its webhook and schedule will be disabled. Run history is retained.`
        : action.kind === 'duplicate' ? 'Copy the saved steps into a new draft. Run history, webhooks, and schedules are not copied.'
          : 'Give this workflow a name your team can easily find.'}</p>
      {action.kind !== 'archive' && <label className="mt-5 block text-sm text-gray-300">Workflow name
        <input autoFocus required maxLength={120} value={name} onChange={e => setName(e.target.value)} disabled={pending}
          className="mt-2 w-full rounded-lg border border-[var(--ws-line)]/15 bg-[var(--ws-surface-070708)]/20 px-3 py-2.5 text-base text-[var(--ws-ink)] outline-none focus:border-[var(--ws-accent-soft)]/60" />
      </label>}
      {error && <p role="alert" className="mt-4 text-sm text-red-300">{error}</p>}
      <div className="mt-6 flex justify-end gap-2">
        <button type="button" onClick={onClose} disabled={pending} autoFocus={action.kind === 'archive'} className={ui.btnOutline}>Cancel</button>
        <button type="submit" disabled={pending || !name.trim()} className={action.kind === 'archive' ? ui.btnDanger : ui.btnPrimary}>
          {pending && <Loader2 className="h-4 w-4 animate-spin" />}{pending ? 'Saving…' : title}
        </button>
      </div>
    </form>
  </dialog>
}
