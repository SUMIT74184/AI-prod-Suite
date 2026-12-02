'use client'

import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from 'react'
import { apiFetch } from '@/lib/api'
import { useWorkspace } from '@/lib/workspace'

// Shape of GET /api/py/workspaces/current/policy (backend/app/routers/policy.py)
export interface Policy {
  workspace_kind: 'personal' | 'team'
  can_edit: boolean
  modules: { id: string; label: string }[]
  disabled_modules: string[]
  blocked_domains: string[]
  daily_ai_limit: number | null
  updated_at: string | null
  applies_to_me: boolean
  my_blocked_modules: string[]
  my_ai_requests_24h: number
  max_blocked_domains: number
}

interface PolicyState {
  policy: Policy | null
  /** Modules the signed-in person can't open in this workspace. */
  blocked: string[]
  refresh: () => Promise<void>
  setPolicy: (p: Policy) => void
}

const PolicyContext = createContext<PolicyState | null>(null)

/** Loads the current workspace's parental-control rules; reloads when the workspace changes. */
export function PolicyProvider({ children }: { children: ReactNode }) {
  const { current } = useWorkspace()
  const [policy, setPolicy] = useState<Policy | null>(null)

  const refresh = useCallback(async () => {
    try {
      const res = await apiFetch('/api/py/workspaces/current/policy')
      setPolicy(res.ok ? await res.json() : null)
    } catch {
      setPolicy(null)
    }
  }, [])

  useEffect(() => {
    setPolicy(null)
    if (current) refresh()
  }, [current?.id, refresh]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <PolicyContext.Provider value={{ policy, blocked: policy?.my_blocked_modules ?? [], refresh, setPolicy }}>
      {children}
    </PolicyContext.Provider>
  )
}

export function usePolicy(): PolicyState {
  const ctx = useContext(PolicyContext)
  if (!ctx) throw new Error('usePolicy must be used inside <PolicyProvider>')
  return ctx
}
