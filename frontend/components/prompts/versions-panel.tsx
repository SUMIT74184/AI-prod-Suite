'use client'

// The Prompt Library's Versions tab: every saved version, which one is live for workflows,
// what changed, and which workflows use the prompt.

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { ArrowUpRight, Eye, Loader2, Radio, RotateCcw, Workflow } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ui } from '@/components/workspace/kit'
import { apiFetch, apiError } from '@/lib/api'
import { diffLines } from '@/lib/prompts'

type Version = { version_number: number; system_prompt: string; user_prompt: string; created_at: string | null }
type Detail = { id: string; latest_version: number; live_version: number; pinned_live: boolean; versions: Version[] }
type Usage = { workflow_id: string; name: string; published_version: number | null; in_published: boolean; versions: (number | null)[] }

export default function VersionsPanel({
  promptId, refreshKey, editorSystem, editorUser, onRestore, onChanged, notify,
}: {
  promptId: string | null
  /** Changes when a version is saved, so the list reloads */
  refreshKey: unknown
  editorSystem: string
  editorUser: string
  onRestore: (v: Version) => void
  onChanged: () => void
  notify: (message: string, type: 'success' | 'error') => void
}) {
  const [detail, setDetail] = useState<Detail | null>(null)
  const [usage, setUsage] = useState<Usage[]>([])
  const [open, setOpen] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)

  const load = async () => {
    if (!promptId) return
    const [d, u] = await Promise.all([
      apiFetch(`/api/py/prompt-playground/prompts/${promptId}`),
      apiFetch(`/api/py/prompt-playground/prompts/${promptId}/usage`),
    ])
    if (d.ok) setDetail(await d.json())
    if (u.ok) setUsage(await u.json())
  }

  useEffect(() => {
    setDetail(null)
    setUsage([])
    setOpen(null)
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [promptId, refreshKey])

  const setLive = async (version: number | null) => {
    setBusy(true)
    try {
      const res = await apiFetch(`/api/py/prompt-playground/prompts/${promptId}/live`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ version }),
      })
      if (!res.ok) return notify(await apiError(res, 'Couldn’t change the live version'), 'error')
      setDetail(await res.json())
      onChanged()
      notify(version === null ? 'Live now follows the latest version' : `v${version} is live for workflows`, 'success')
    } finally {
      setBusy(false)
    }
  }

  if (!promptId) {
    return <p className="p-6 text-center text-[12.5px] text-gray-600">Save the prompt to start keeping versions.</p>
  }
  if (!detail) {
    return <p className="flex items-center justify-center gap-2 p-6 text-[12.5px] text-gray-500"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading versions…</p>
  }

  const followers = usage.filter(u => u.versions.includes(null)).length

  return (
    <div className="divide-y divide-[var(--ws-line)]/[0.05]">
      {/* What "live" means, and who follows it */}
      <div className="space-y-2 px-4 py-3.5">
        <p className="flex items-center gap-2 text-[12.5px] text-gray-200">
          <Radio className="h-3.5 w-3.5 text-emerald-400" />
          Live for workflows: v{detail.live_version}
          {!detail.pinned_live && <span className="text-gray-500">(latest)</span>}
        </p>
        <p className="text-[11.5px] leading-snug text-gray-500">
          Workflow steps set to <span className="text-gray-300">Live</span> run this version. Saving a new version
          {detail.pinned_live ? ' doesn’t change it until you make that version live.' : ' makes it live straight away, because live follows the latest.'}
        </p>
        {detail.pinned_live && (
          <button disabled={busy} onClick={() => setLive(null)} className="text-[11.5px] text-[var(--ws-accent-soft)] hover:underline disabled:opacity-50">
            Always use the latest version instead
          </button>
        )}
      </div>

      {/* Used by */}
      <div className="px-4 py-3.5">
        <p className={cn(ui.mono, 'mb-2 flex items-center gap-1.5')}><Workflow className="h-3 w-3" /> Used by · {usage.length}</p>
        {usage.length === 0 ? (
          <p className="text-[11.5px] leading-snug text-gray-600">No workflow uses this prompt yet. Add a <span className="text-gray-400">Library prompt</span> step in Workflows.</p>
        ) : (
          <ul className="space-y-1.5">
            {usage.map(u => (
              <li key={u.workflow_id} className="flex items-center justify-between gap-2 text-[12px]">
                <Link href={`/modules/workflow-automation?workflow=${u.workflow_id}`} className="flex min-w-0 items-center gap-1 truncate text-gray-300 hover:text-[var(--ws-ink)]">
                  <span className="truncate">{u.name}</span> <ArrowUpRight className="h-3 w-3 shrink-0" />
                </Link>
                <span className="shrink-0 font-mono text-[10px] text-gray-500">
                  {u.versions.map(v => (v === null ? 'live' : `v${v}`)).join(', ')}{!u.in_published && ' · draft'}
                </span>
              </li>
            ))}
          </ul>
        )}
        {followers > 0 && (
          <p className="mt-2 text-[11px] leading-snug text-amber-200/80">
            {followers} workflow{followers > 1 ? 's follow' : ' follows'} the live version: changing it changes what they send on their next run.
          </p>
        )}
      </div>

      {/* Versions, newest first */}
      {[...detail.versions].reverse().map(v => {
        const isLive = v.version_number === detail.live_version
        const isOpen = open === v.version_number
        return (
          <div key={v.version_number} className="px-4 py-3">
            <div className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-2 text-[12.5px] text-gray-200">
                v{v.version_number}
                {isLive && <span className="rounded-full border border-emerald-400/30 px-1.5 py-px font-mono text-[9.5px] uppercase tracking-wider text-emerald-300">live</span>}
                {v.version_number === detail.latest_version && <span className="font-mono text-[9.5px] uppercase tracking-wider text-gray-500">latest</span>}
              </span>
              <span className="font-mono text-[10px] text-gray-600">{v.created_at ? new Date(v.created_at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' }) : ''}</span>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <button onClick={() => setOpen(isOpen ? null : v.version_number)} className={cn(ui.btnOutline, 'h-7 px-2.5 text-[11.5px]')}>
                <Eye className="h-3 w-3" /> {isOpen ? 'Hide' : 'Changes'}
              </button>
              <button onClick={() => onRestore(v)} className={cn(ui.btnOutline, 'h-7 px-2.5 text-[11.5px]')} title="Put this version's text in the editor">
                <RotateCcw className="h-3 w-3" /> Restore
              </button>
              {!(isLive && detail.pinned_live) && (
                <button disabled={busy} onClick={() => setLive(v.version_number)} className={cn(ui.btnOutline, 'h-7 px-2.5 text-[11.5px]')}>
                  <Radio className="h-3 w-3" /> {isLive ? 'Keep live' : 'Make live'}
                </button>
              )}
            </div>
            {isOpen && (
              <div className="mt-2.5 space-y-2">
                <p className="text-[11px] text-gray-500">Differences from what’s in the editor now (<span className="text-red-300">− v{v.version_number}</span>, <span className="text-emerald-300">+ editor</span>):</p>
                <Diff label="System" before={v.system_prompt} after={editorSystem} />
                <Diff label="User" before={v.user_prompt} after={editorUser} />
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

function Diff({ label, before, after }: { label: string; before: string; after: string }) {
  const lines = diffLines(before, after)
  const changed = lines.some(l => l.op !== ' ')
  return (
    <div>
      <p className={cn(ui.mono, 'mb-1')}>{label}{!changed && ' · same'}</p>
      {changed && (
        <pre className="max-h-48 overflow-auto rounded-lg border border-[var(--ws-line)]/[0.07] bg-[var(--ws-surface-0c0d0f)] p-2 font-mono text-[11px] leading-relaxed">
          {lines.map((l, i) => (
            <div key={i} className={l.op === '-' ? 'bg-red-500/10 text-red-300' : l.op === '+' ? 'bg-emerald-500/10 text-emerald-300' : 'text-gray-500'}>
              {l.op} {l.text || ' '}
            </div>
          ))}
        </pre>
      )}
    </div>
  )
}
