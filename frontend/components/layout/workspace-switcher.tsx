'use client'

import { FormEvent, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { AlertTriangle, Check, ChevronsUpDown, Loader2, Mail, Plus, RefreshCw, Users } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useWorkspace, Workspace } from '@/lib/workspace'

function Initial({ ws, className }: { ws: Pick<Workspace, 'name' | 'kind'>; className?: string }) {
  return (
    <span
      className={cn(
        'flex shrink-0 items-center justify-center rounded-lg border font-mono text-[11px] uppercase',
        ws.kind === 'team'
          ? 'border-[#c4b5fd]/30 bg-[#7c3aed]/10 text-[#c4b5fd]'
          : 'border-[var(--ws-accent)]/30 bg-[var(--ws-accent)]/10 text-[var(--ws-accent-soft)]',
        className
      )}
    >
      {ws.name.trim().charAt(0) || '·'}
    </span>
  )
}

export default function WorkspaceSwitcher({ collapsed }: { collapsed: boolean }) {
  const { workspaces, current, invites, loading, error: loadError, refresh, switchTo, createWorkspace, acceptInvite, declineInvite } = useWorkspace()
  const [open, setOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  useEffect(() => {
    if (!open) {
      setCreating(false)
      setError(null)
      setName('')
    }
  }, [open])

  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong')
    } finally {
      setBusy(null)
    }
  }

  const onCreate = (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return
    run('create', async () => {
      const ws = await createWorkspace(name.trim())
      switchTo(ws.id)
    })
  }

  if (!current && loadError && !loading) {
    return (
      <div className="relative px-3 pt-4">
        <button
          onClick={() => refresh()}
          title={`Workspaces unavailable: ${loadError} Click to retry.`}
          className={cn(
            'flex w-full items-center gap-2 rounded-xl border border-amber-400/25 bg-amber-500/[0.05] text-left text-amber-200 transition-colors hover:bg-amber-500/[0.1]',
            collapsed ? 'h-10 justify-center' : 'px-2.5 py-2'
          )}
        >
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {!collapsed && (
            <span className="min-w-0 flex-1">
              <span className="block text-[12.5px]">Workspaces unavailable</span>
              <span className="block truncate text-[11px] text-amber-200/70">{loadError}</span>
            </span>
          )}
          {!collapsed && <RefreshCw className="h-3.5 w-3.5 shrink-0" />}
        </button>
      </div>
    )
  }

  if (!current) {
    return (
      <div className={cn('relative px-3 pt-4', collapsed && 'flex justify-center')}>
        <div className={cn('h-11 animate-pulse rounded-xl bg-[var(--ws-overlay)]/[0.03]', collapsed ? 'w-10' : 'w-full')} />
      </div>
    )
  }

  return (
    <div ref={ref} className="relative px-3 pt-4">
      <button
        onClick={() => setOpen(o => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        title={collapsed ? `${current.name} (${current.role})` : undefined}
        className={cn(
          'group relative flex w-full items-center gap-2.5 rounded-xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.02] text-left transition-colors hover:border-[var(--ws-line)]/20 hover:bg-[var(--ws-overlay)]/[0.04]',
          collapsed ? 'h-10 justify-center' : 'px-2 py-1.5'
        )}
      >
        <Initial ws={current} className="h-7 w-7" />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[13px] text-gray-100">{current.name}</span>
              <span className="block font-mono text-[9.5px] uppercase tracking-[0.14em] text-gray-500">
                {current.kind === 'team' ? `Team · ${current.role}` : 'Personal'}
              </span>
            </span>
            <ChevronsUpDown className="h-3.5 w-3.5 shrink-0 text-gray-500 group-hover:text-gray-300" />
          </>
        )}
        {invites.length > 0 && (
          <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--ws-accent)] px-1 font-mono text-[9px] text-[var(--ws-button-foreground)]">
            {invites.length}
          </span>
        )}
      </button>

      {open && (
        <div
          role="menu"
          className={cn(
            'absolute z-[120] mt-2 w-[260px] overflow-hidden rounded-xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)]/95 p-1 shadow-[0_20px_50px_-12px_rgba(0,0,0,0.8)] backdrop-blur-xl',
            collapsed ? 'left-3' : 'left-3 right-3 w-auto'
          )}
        >
          <p className="px-2.5 pb-1 pt-2 font-mono text-[9.5px] uppercase tracking-[0.16em] text-gray-500">Workspaces</p>
          <div className="max-h-64 overflow-y-auto">
            {workspaces.map(ws => (
              <button
                key={ws.id}
                role="menuitem"
                onClick={() => (ws.id === current.id ? setOpen(false) : switchTo(ws.id))}
                className="flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-[var(--ws-overlay)]/[0.06]"
              >
                <Initial ws={ws} className="h-6 w-6 text-[10px]" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] text-gray-200">{ws.name}</span>
                  <span className="block text-[11px] text-gray-500">
                    {ws.kind === 'team' ? `${ws.members} member${ws.members === 1 ? '' : 's'} · ${ws.role}` : 'Only you'}
                  </span>
                </span>
                {ws.id === current.id && <Check className="h-3.5 w-3.5 shrink-0 text-[var(--ws-accent-soft)]" />}
              </button>
            ))}
          </div>

          {invites.length > 0 && (
            <>
              <div className="mx-1 my-1 h-px bg-[var(--ws-overlay)]/[0.06]" />
              <p className="px-2.5 pb-1 pt-1.5 font-mono text-[9.5px] uppercase tracking-[0.16em] text-[var(--ws-accent-soft)]">
                Invites
              </p>
              {invites.map(inv => (
                <div key={inv.id} className="rounded-lg px-2 py-1.5">
                  <div className="flex items-start gap-2">
                    <Mail className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gray-500" />
                    <p className="min-w-0 text-[12.5px] leading-snug text-gray-300">
                      <span className="text-[var(--ws-ink)]">{inv.workspace_name}</span> as {inv.role}
                      {inv.invited_by && <span className="text-gray-500"> · from {inv.invited_by}</span>}
                    </p>
                  </div>
                  <div className="mt-1.5 flex gap-1.5 pl-5">
                    <button
                      disabled={busy !== null}
                      onClick={() => run(`accept-${inv.id}`, async () => switchTo((await acceptInvite(inv.id)).id))}
                      className="inline-flex items-center gap-1 rounded-full bg-[var(--ws-button)] px-2.5 py-0.5 text-[12px] text-[var(--ws-button-foreground)] hover:bg-[var(--ws-accent-soft)] disabled:opacity-50"
                    >
                      {busy === `accept-${inv.id}` && <Loader2 className="h-3 w-3 animate-spin" />}
                      Join
                    </button>
                    <button
                      disabled={busy !== null}
                      onClick={() => run(`decline-${inv.id}`, () => declineInvite(inv.id))}
                      className="rounded-full border border-[var(--ws-line)]/[0.12] px-2.5 py-0.5 text-[12px] text-gray-400 hover:text-[var(--ws-ink)] disabled:opacity-50"
                    >
                      Decline
                    </button>
                  </div>
                </div>
              ))}
            </>
          )}

          <div className="mx-1 my-1 h-px bg-[var(--ws-overlay)]/[0.06]" />
          {creating ? (
            <form onSubmit={onCreate} className="space-y-1.5 px-1.5 py-1.5">
              <input
                autoFocus
                value={name}
                maxLength={80}
                onChange={e => setName(e.target.value)}
                placeholder="Team name"
                aria-label="Team workspace name"
                className="ws-field h-8 w-full px-2.5 text-[13px]"
              />
              <div className="flex justify-end gap-1.5">
                <button type="button" onClick={() => setCreating(false)} className="rounded-full px-2.5 py-0.5 text-[12px] text-gray-400 hover:text-[var(--ws-ink)]">
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!name.trim() || busy !== null}
                  className="inline-flex items-center gap-1 rounded-full bg-[var(--ws-button)] px-2.5 py-0.5 text-[12px] text-[var(--ws-button-foreground)] hover:bg-[var(--ws-accent-soft)] disabled:opacity-50"
                >
                  {busy === 'create' && <Loader2 className="h-3 w-3 animate-spin" />}
                  Create
                </button>
              </div>
            </form>
          ) : (
            <button
              role="menuitem"
              onClick={() => setCreating(true)}
              className="flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-[13px] text-gray-300 transition-colors hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)]"
            >
              <Plus className="h-3.5 w-3.5" /> New team workspace
            </button>
          )}
          <Link
            href="/modules/settings?tab=members"
            onClick={() => setOpen(false)}
            className="flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-[13px] text-gray-300 transition-colors hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)]"
          >
            <Users className="h-3.5 w-3.5" /> Members
          </Link>
          {error && <p className="px-2.5 pb-1.5 pt-1 text-[12px] text-red-300">{error}</p>}
          {loading && <p className="px-2.5 pb-1.5 text-[11px] text-gray-600">Loading…</p>}
        </div>
      )}
    </div>
  )
}
