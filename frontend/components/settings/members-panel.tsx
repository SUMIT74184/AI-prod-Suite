'use client'

import { confirmAction } from '@/components/feedback/dialogs'

import { FormEvent, useCallback, useEffect, useState } from 'react'
import { Loader2, LogOut, Mail, Pencil, Plus, Trash2, Users, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MonoLabel, ui } from '@/components/workspace/kit'
import { apiError, apiFetch } from '@/lib/api'
import { Role, ROLES, useWorkspace } from '@/lib/workspace'

// Shape returned by GET /api/py/workspaces/current/members
interface MembersData {
  workspace: { id: string; name: string; kind: 'personal' | 'team' }
  my_role: Role
  me: string
  members: { user_id: string; email: string | null; name: string | null; role: Role; joined_at: string }[]
  invites: { id: string; email: string; role: Role; invited_by: string | null; created_at: string }[]
}

function RoleSelect({ value, onChange, disabled, label }: { value: Role; onChange: (r: Role) => void; disabled?: boolean; label: string }) {
  return (
    <select
      value={value}
      disabled={disabled}
      aria-label={label}
      onChange={e => onChange(e.target.value as Role)}
      className="ws-field h-8 cursor-pointer px-2.5 text-[12.5px] disabled:cursor-default disabled:opacity-70"
    >
      {ROLES.map(r => (
        <option key={r.value} value={r.value} className="bg-[var(--ws-surface-111113)]">
          {r.label}
        </option>
      ))}
    </select>
  )
}

export default function MembersPanel() {
  const { workspaces, refresh: refreshWorkspaces, createWorkspace, switchTo } = useWorkspace()
  const [data, setData] = useState<MembersData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('editor')
  const [renaming, setRenaming] = useState(false)
  const [newName, setNewName] = useState('')
  const [teamName, setTeamName] = useState('')

  const load = useCallback(async () => {
    const res = await apiFetch('/api/py/workspaces/current/members')
    if (res.ok) setData(await res.json())
    else setError(await apiError(res, 'Could not load members'))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const act = async (key: string, fn: () => Promise<Response>, onOk?: () => void | Promise<void>) => {
    setBusy(key)
    setError(null)
    setNotice(null)
    try {
      const res = await fn()
      if (!res.ok) {
        setError(await apiError(res))
        return
      }
      await onOk?.()
      await load()
    } catch {
      setError('Could not reach the server.')
    } finally {
      setBusy(null)
    }
  }

  const json = (method: string, body: unknown) => ({
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

  const invite = (e: FormEvent) => {
    e.preventDefault()
    const addr = email.trim()
    if (!addr) return
    act('invite', () => apiFetch('/api/py/workspaces/current/invites', json('POST', { email: addr, role })), () => {
      setEmail('')
      setNotice(`Invited ${addr}. No email is sent: ask them to sign in with that address and accept from the workspace menu.`)
    })
  }

  const rename = (e: FormEvent) => {
    e.preventDefault()
    if (!newName.trim()) return
    act('rename', () => apiFetch('/api/py/workspaces/current', json('PATCH', { name: newName.trim() })), async () => {
      setRenaming(false)
      await refreshWorkspaces()
    })
  }

  const createTeam = async (e: FormEvent) => {
    e.preventDefault()
    if (!teamName.trim()) return
    setBusy('create')
    setError(null)
    try {
      const ws = await createWorkspace(teamName.trim())
      switchTo(ws.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create the workspace')
      setBusy(null)
    }
  }

  if (!data) {
    return (
      <section className="ws-panel p-6">
        {error ? <p className="text-[13.5px] text-red-300">{error}</p> : <Loader2 className="h-4 w-4 animate-spin text-gray-500" />}
      </section>
    )
  }

  const isOwner = data.my_role === 'owner'
  const isTeam = data.workspace.kind === 'team'
  const ownerCount = data.members.filter(m => m.role === 'owner').length

  return (
    <div className="space-y-6">
      {/* Workspace */}
      <section className="ws-panel p-6">
        <MonoLabel index="01">Workspace</MonoLabel>
        {renaming ? (
          <form onSubmit={rename} className="mt-3 flex max-w-md items-center gap-2">
            <input
              autoFocus
              value={newName}
              maxLength={80}
              onChange={e => setNewName(e.target.value)}
              aria-label="Workspace name"
              className="ws-field h-10 flex-1 px-3.5 text-[14px]"
            />
            <button type="submit" disabled={busy === 'rename'} className={ui.btnPrimary}>
              {busy === 'rename' && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Save
            </button>
            <button type="button" onClick={() => setRenaming(false)} className={ui.iconBtn} aria-label="Cancel">
              <X className="h-4 w-4" />
            </button>
          </form>
        ) : (
          <div className="mt-2 flex items-center gap-2">
            <h2 className="text-[19px] tracking-tight text-[var(--ws-ink)]">{data.workspace.name}</h2>
            {isOwner && (
              <button
                onClick={() => {
                  setNewName(data.workspace.name)
                  setRenaming(true)
                }}
                className={ui.iconBtn}
                aria-label="Rename workspace"
              >
                <Pencil className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}
        <p className="mt-1 text-[13px] text-gray-500">
          {isTeam ? 'Team workspace' : 'Personal workspace'} · you are {data.my_role === 'owner' ? 'an' : 'a'} {data.my_role}.
          Conversations, prompts, GitHub reviews and notification settings are shared by everyone here.
        </p>

        {!isTeam && (
          <div className="mt-5 rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] p-4">
            <p className="text-[13.5px] text-gray-300">
              A personal workspace is just for you. To work with others, create a team workspace and invite them.
            </p>
            <form onSubmit={createTeam} className="mt-3 flex max-w-md items-center gap-2">
              <input
                value={teamName}
                maxLength={80}
                onChange={e => setTeamName(e.target.value)}
                placeholder="Team name"
                aria-label="Team workspace name"
                className="ws-field h-10 flex-1 px-3.5 text-[14px]"
              />
              <button type="submit" disabled={!teamName.trim() || busy === 'create'} className={ui.btnPrimary}>
                {busy === 'create' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                Create
              </button>
            </form>
          </div>
        )}
      </section>

      {(error || notice) && (
        <p
          role="status"
          className={cn(
            'rounded-xl border px-4 py-3 text-[13px]',
            error ? 'border-red-400/20 bg-red-500/[0.05] text-red-300' : 'border-emerald-400/20 bg-emerald-500/[0.05] text-emerald-200'
          )}
        >
          {error || notice}
        </p>
      )}

      {/* Invite */}
      {isTeam && isOwner && (
        <section className="ws-panel p-6">
          <MonoLabel index="02">Invite</MonoLabel>
          <form onSubmit={invite} className="mt-4 flex flex-wrap items-center gap-2">
            <input
              type="email"
              required
              value={email}
              onChange={e => setEmail(e.target.value)}
              placeholder="name@company.com"
              aria-label="Email address to invite"
              className="ws-field h-10 min-w-[220px] flex-1 px-3.5 text-[14px]"
            />
            <RoleSelect value={role} onChange={setRole} label="Role for the invite" />
            <button type="submit" disabled={!email.trim() || busy === 'invite'} className={ui.btnPrimary}>
              {busy === 'invite' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Mail className="h-3.5 w-3.5" />}
              Invite
            </button>
          </form>
          <p className="mt-2 text-[12px] text-gray-600">{ROLES.find(r => r.value === role)?.hint}. Invites expire after 14 days.</p>

          {data.invites.length > 0 && (
            <ul className="mt-5 divide-y divide-[var(--ws-line)]/[0.05] border-t border-[var(--ws-line)]/[0.05]">
              {data.invites.map(inv => (
                <li key={inv.id} className="flex items-center justify-between gap-3 py-2.5">
                  <div className="min-w-0">
                    <p className="truncate text-[13.5px] text-gray-200">{inv.email}</p>
                    <p className="text-[11.5px] text-gray-500">
                      Pending · {inv.role}
                      {inv.invited_by && ` · invited by ${inv.invited_by}`}
                    </p>
                  </div>
                  <button
                    onClick={() => act(`revoke-${inv.id}`, () => apiFetch(`/api/py/workspaces/current/invites/${inv.id}`, { method: 'DELETE' }))}
                    disabled={busy !== null}
                    className={ui.btnOutline}
                  >
                    {busy === `revoke-${inv.id}` && <Loader2 className="h-3 w-3 animate-spin" />} Revoke
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Members */}
      <section className="ws-panel p-6">
        <MonoLabel index={isTeam && isOwner ? '03' : '02'}>
          <Users className="h-3 w-3" /> Members · {data.members.length}
        </MonoLabel>
        <ul className="mt-4 divide-y divide-[var(--ws-line)]/[0.05]">
          {data.members.map(m => {
            const isMe = m.user_id === data.me
            const lastOwner = m.role === 'owner' && ownerCount === 1
            return (
              <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="flex min-w-0 items-center gap-3">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[var(--ws-line)]/10 bg-[var(--ws-overlay)]/[0.04] text-[12px] uppercase text-gray-300">
                    {(m.name || m.email || '?').charAt(0)}
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-[13.5px] text-gray-100">
                      {m.name || m.email || m.user_id}
                      {isMe && <span className="text-gray-500"> (you)</span>}
                    </p>
                    {m.email && <p className="truncate text-[12px] text-gray-500">{m.email}</p>}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {isTeam && isOwner ? (
                    <RoleSelect
                      value={m.role}
                      label={`Role for ${m.name || m.email || 'member'}`}
                      disabled={busy !== null || lastOwner}
                      onChange={r =>
                        act(`role-${m.user_id}`, () =>
                          apiFetch(`/api/py/workspaces/current/members/${m.user_id}`, json('PATCH', { role: r })),
                          // Changing your own role changes what this page lets you do
                          isMe ? refreshWorkspaces : undefined
                        )
                      }
                    />
                  ) : (
                    <span className={ui.chip}>{m.role}</span>
                  )}
                  {isTeam && (isMe ? (
                    <button
                      onClick={async () => {
                        if (!(await confirmAction(`Leave ${data.workspace.name}? You'll need a new invite to come back.`))) return
                        act('leave', () => apiFetch(`/api/py/workspaces/current/members/${m.user_id}`, { method: 'DELETE' }), () => {
                          const personal = workspaces.find(w => w.kind === 'personal')
                          if (personal) switchTo(personal.id)
                        })
                      }}
                      disabled={busy !== null || lastOwner}
                      title={lastOwner ? 'Make someone else an owner first' : 'Leave workspace'}
                      className={ui.iconBtn}
                      aria-label="Leave workspace"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                    </button>
                  ) : isOwner ? (
                    <button
                      onClick={async () => {
                        if (!(await confirmAction(`Remove ${m.name || m.email} from ${data.workspace.name}?`))) return
                        act(`remove-${m.user_id}`, () => apiFetch(`/api/py/workspaces/current/members/${m.user_id}`, { method: 'DELETE' }))
                      }}
                      disabled={busy !== null || lastOwner}
                      className={cn(ui.iconBtn, 'hover:text-red-300')}
                      aria-label={`Remove ${m.name || m.email}`}
                    >
                      {busy === `remove-${m.user_id}` ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                    </button>
                  ) : null)}
                </div>
              </li>
            )
          })}
        </ul>
        {isTeam && isOwner && ownerCount === 1 && (
          <p className="mt-3 text-[12px] text-gray-600">A workspace always keeps at least one owner.</p>
        )}
      </section>
    </div>
  )
}
