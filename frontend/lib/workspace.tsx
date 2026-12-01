'use client'

import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { useAuth } from '@clerk/nextjs'
import { apiError, apiFetch, getWorkspaceId, setWorkspaceId, WORKSPACE_RESET_EVENT } from '@/lib/api'

// Shapes returned by backend/app/routers/workspaces.py
export type Role = 'owner' | 'editor' | 'reviewer' | 'viewer'

export interface Workspace {
  id: string
  name: string
  kind: 'personal' | 'team'
  role: Role
  members: number
  created_at: string
}

export interface Invite {
  id: string
  role: Role
  workspace_id: string
  workspace_name: string
  invited_by: string | null
  created_at: string
}

export const ROLES: { value: Role; label: string; hint: string }[] = [
  { value: 'owner', label: 'Owner', hint: 'Everything, plus members and notification settings' },
  { value: 'editor', label: 'Editor', hint: 'Run agents, create and edit prompts and chats' },
  { value: 'reviewer', label: 'Reviewer', hint: 'Read-only for now, like Viewer' },
  { value: 'viewer', label: 'Viewer', hint: 'Read everything, change nothing' },
]

interface WorkspaceState {
  workspaces: Workspace[]
  current: Workspace | null
  invites: Invite[]
  loading: boolean
  /** Why the workspace list couldn't load (backend down, signed out...), or null. */
  error: string | null
  /** Make `id` this tab's workspace and reload the page into it. */
  switchTo: (id: string) => void
  refresh: () => Promise<void>
  /** Create a team workspace; returns it, or throws with the backend's message. */
  createWorkspace: (name: string) => Promise<Workspace>
  acceptInvite: (id: string) => Promise<Workspace>
  declineInvite: (id: string) => Promise<void>
}

const WorkspaceContext = createContext<WorkspaceState | null>(null)

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { isSignedIn } = useAuth()
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [invites, setInvites] = useState<Invite[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      // No workspace header: these list across workspaces and must work even if the stored one is gone
      const [wsRes, invRes] = await Promise.all([
        apiFetch('/api/py/workspaces', { workspace: false }),
        apiFetch('/api/py/workspaces/invites', { workspace: false }),
      ])
      if (wsRes.ok) {
        const list: Workspace[] = await wsRes.json()
        setWorkspaces(list)
        const stored = getWorkspaceId()
        if (stored && !list.some(w => w.id === stored)) setWorkspaceId(null)
        setSelectedId(getWorkspaceId())
        setError(null)
      } else if (wsRes.status === 404 || wsRes.status >= 500) {
        // 404: the backend is older than this page; 500/502/503: down, misconfigured, or not migrated
        setError(await apiError(wsRes, `The backend answered ${wsRes.status}.`))
      } else {
        setError(await apiError(wsRes, 'Could not load workspaces.'))
      }
      if (invRes.ok) setInvites(await invRes.json())
    } catch (e) {
      console.error('Failed to load workspaces:', e)
      setError("Can't reach the backend.")
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (isSignedIn) refresh()
  }, [isSignedIn, refresh])

  useEffect(() => {
    // apiFetch found the stored workspace gone (e.g. we were removed) and fell back to personal
    const onReset = () => refresh()
    window.addEventListener(WORKSPACE_RESET_EVENT, onReset)
    return () => window.removeEventListener(WORKSPACE_RESET_EVENT, onReset)
  }, [refresh])

  const current = useMemo(
    () => workspaces.find(w => w.id === selectedId) ?? workspaces.find(w => w.kind === 'personal') ?? null,
    [workspaces, selectedId]
  )

  const switchTo = useCallback((id: string) => {
    const target = workspaces.find(w => w.id === id)
    setWorkspaceId(target?.kind === 'personal' ? null : id)
    // Conversation ids in the URL belong to the old workspace; keep only the settings tab
    const { pathname, search } = window.location
    const keep = pathname.startsWith('/modules/settings') ? search : ''
    window.location.assign(pathname + keep)
  }, [workspaces])

  const createWorkspace = useCallback(async (name: string) => {
    const res = await apiFetch('/api/py/workspaces', {
      method: 'POST',
      workspace: false,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    })
    if (!res.ok) throw new Error(await apiError(res, 'Could not create the workspace'))
    const ws: Workspace = await res.json()
    await refresh()
    return ws
  }, [refresh])

  const acceptInvite = useCallback(async (id: string) => {
    const res = await apiFetch(`/api/py/workspaces/invites/${id}/accept`, { method: 'POST', workspace: false })
    if (!res.ok) throw new Error(await apiError(res, 'Could not accept the invite'))
    const ws: Workspace = await res.json()
    await refresh()
    return ws
  }, [refresh])

  const declineInvite = useCallback(async (id: string) => {
    const res = await apiFetch(`/api/py/workspaces/invites/${id}`, { method: 'DELETE', workspace: false })
    if (!res.ok && res.status !== 404) throw new Error(await apiError(res, 'Could not decline the invite'))
    await refresh()
  }, [refresh])

  const value = useMemo<WorkspaceState>(
    () => ({ workspaces, current, invites, loading, error, switchTo, refresh, createWorkspace, acceptInvite, declineInvite }),
    [workspaces, current, invites, loading, error, switchTo, refresh, createWorkspace, acceptInvite, declineInvite]
  )
  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}

export function useWorkspace(): WorkspaceState {
  const ctx = useContext(WorkspaceContext)
  if (!ctx) throw new Error('useWorkspace must be used inside <WorkspaceProvider>')
  return ctx
}
