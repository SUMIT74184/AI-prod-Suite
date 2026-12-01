'use client'

import { getToken } from '@clerk/nextjs'

/**
 * Call the FastAPI backend as the signed-in user, in the current workspace.
 *
 * Paths are same-origin (`/api/py/...`) and reach the backend through the
 * rewrite in next.config.mjs. The Clerk session token goes in the
 * Authorization header; the backend verifies it on every request.
 *
 * The current workspace goes in `X-Workspace-Id` (see lib/workspace.tsx).
 * Each tab keeps its own current workspace in memory, so switching in one tab
 * never redirects another tab's writes; localStorage only seeds new tabs.
 *
 * EventSource can't set headers, so SSE streams rely on Clerk's `__session`
 * cookie instead, which the browser sends because the path is same-origin.
 * The backend runs those streams in the workspace the job was created in.
 */

const WORKSPACE_KEY = 'prodsuite.workspaceId'
export const WORKSPACE_RESET_EVENT = 'workspace-reset'

let currentWorkspaceId: string | null | undefined

export function getWorkspaceId(): string | null {
  if (currentWorkspaceId === undefined) {
    try {
      currentWorkspaceId = typeof window === 'undefined' ? null : localStorage.getItem(WORKSPACE_KEY)
    } catch {
      currentWorkspaceId = null
    }
  }
  return currentWorkspaceId ?? null
}

/** Set this tab's workspace (null = personal) and remember it for new tabs. */
export function setWorkspaceId(id: string | null) {
  currentWorkspaceId = id
  try {
    if (id) localStorage.setItem(WORKSPACE_KEY, id)
    else localStorage.removeItem(WORKSPACE_KEY)
  } catch {
    // storage blocked: the choice lasts for this tab only
  }
}

export type ApiInit = RequestInit & {
  /** false: send no workspace header (the backend uses the personal workspace). */
  workspace?: false
}

export async function apiFetch(path: string, init: ApiInit = {}): Promise<Response> {
  const { workspace, ...rest } = init
  let token: string | null = null
  try {
    token = await getToken()
  } catch {
    // Clerk not loaded or offline: send the request anyway and let the backend answer 401
  }
  const headers = new Headers(rest.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const wsId = workspace === false ? null : getWorkspaceId()
  if (wsId && !headers.has('X-Workspace-Id')) headers.set('X-Workspace-Id', wsId)

  const res = await fetch(path, { ...rest, headers })

  // Removed from the workspace (or it was deleted): fall back to the personal one, once
  if (res.status === 404 && wsId && headers.get('X-Workspace-Id') === wsId) {
    let detail: unknown
    try {
      detail = (await res.clone().json())?.detail
    } catch {
      // not JSON
    }
    if (detail === 'Workspace not found.') {
      setWorkspaceId(null)
      if (typeof window !== 'undefined') window.dispatchEvent(new Event(WORKSPACE_RESET_EVENT))
      headers.delete('X-Workspace-Id')
      return fetch(path, { ...rest, headers })
    }
  }
  return res
}

/** Read the backend's error message from a failed response. */
export async function apiError(res: Response, fallback = 'Something went wrong'): Promise<string> {
  try {
    const body = await res.json()
    if (typeof body?.detail === 'string') return body.detail
    if (Array.isArray(body?.detail) && typeof body.detail[0]?.msg === 'string') return body.detail[0].msg
  } catch {
    // not JSON
  }
  if (res.status === 401) return 'Your session has expired. Please sign in again.'
  if (res.status === 403) return "You don't have permission to do that."
  return fallback
}
