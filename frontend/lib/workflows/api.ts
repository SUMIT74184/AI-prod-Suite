'use client'

import { apiError, apiFetch } from '@/lib/api'
import {
  FINAL_EVENTS, type BlockDef, type Definition, type HookInfo, type Issue, type Run, type RunEvent, type RunStatus,
  type RunSummary, type ScheduleInfo, type SecretInfo, type StepRun, type TableInfo, type TableRow, type Workflow,
  type WorkflowSummary, type WorkspaceRun,
} from './types'

/** A failed call: the backend's message, and for 422s the per-step problems. */
export class WorkflowApiError extends Error {
  constructor(message: string, public status: number, public issues: Issue[] = []) {
    super(message)
  }
}

async function call<T>(path: string, init: RequestInit = {}, fallback = 'Something went wrong'): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && typeof init.body === 'string') headers.set('Content-Type', 'application/json')
  const res = await apiFetch(path, { ...init, headers })
  if (res.ok) return (await res.json()) as T
  let issues: Issue[] = []
  let message: string | null = null
  try {
    const body = await res.clone().json()
    if (body?.detail && typeof body.detail === 'object' && !Array.isArray(body.detail)) {
      message = body.detail.message ?? null
      issues = Array.isArray(body.detail.errors) ? body.detail.errors : []
    }
  } catch {
    // not JSON
  }
  throw new WorkflowApiError(message ?? (await apiError(res, fallback)), res.status, issues)
}

const json = (body: unknown) => JSON.stringify(body)

// crypto.randomUUID exists only on https and localhost
const requestKey = () =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}${Math.random().toString(36).slice(2)}`

export const workflowsApi = {
  blocks: () => call<BlockDef[]>('/api/py/workflow-blocks'),

  list: (status?: WorkflowSummary['status']) => call<{ items: WorkflowSummary[]; can_edit: boolean }>(`/api/py/workflows${status ? `?status=${status}` : ''}`),
  get: (id: string) => call<Workflow>(`/api/py/workflows/${id}`),
  create: (name: string, definition: Definition) =>
    call<Workflow>('/api/py/workflows', { method: 'POST', body: json({ name, definition }) }),
  save: (id: string, body: { name?: string; definition?: Definition; updated_at?: string }) =>
    call<Workflow>(`/api/py/workflows/${id}`, { method: 'PUT', body: json(body) }),
  archive: (id: string) => call<{ status: string }>(`/api/py/workflows/${id}`, { method: 'DELETE' }),
  validate: (id: string, definition?: Definition) =>
    call<{ valid: boolean; errors: Issue[] }>(`/api/py/workflows/${id}/validate`, {
      method: 'POST', body: json(definition ? { definition } : {}),
    }),
  publish: (id: string) => call<{ version: number; created: boolean }>(`/api/py/workflows/${id}/publish`, { method: 'POST' }),

  startRun: (id: string, body: { input?: Record<string, unknown>; version?: 'draft' | number | null; from_node?: string; reuse_run_id?: string }) =>
    call<{ run_id: string; status: string; created: boolean }>(`/api/py/workflows/${id}/runs`, {
      method: 'POST', body: json(body), headers: { 'Idempotency-Key': requestKey() },
    }),
  runs: (id: string, limit = 15) => call<{ items: RunSummary[]; next_cursor: string | null }>(`/api/py/workflows/${id}/runs?limit=${limit}`),
  /** Newest runs across all the workspace's workflows. */
  recentRuns: (limit = 20, statuses: RunStatus[] = []) => {
    const q = new URLSearchParams({ limit: String(limit) })
    statuses.forEach(s => q.append('status', s))
    return call<{ items: WorkspaceRun[] }>(`/api/py/workflow-runs?${q}`)
  },
  run: (runId: string) => call<Run>(`/api/py/workflow-runs/${runId}`),
  step: (runId: string, nodeId: string) => call<StepRun>(`/api/py/workflow-runs/${runId}/steps/${encodeURIComponent(nodeId)}`),
  cancel: (runId: string) => call<{ status: string }>(`/api/py/workflow-runs/${runId}/cancel`, { method: 'POST' }),
  retry: (runId: string) => call<{ run_id: string }>(`/api/py/workflow-runs/${runId}/retry`, { method: 'POST' }),

  secrets: () => call<{ configured: boolean; can_edit: boolean; items: SecretInfo[] }>('/api/py/workflow-secrets'),
  putSecret: (name: string, value: string) =>
    call<{ name: string; created: boolean }>(`/api/py/workflow-secrets/${encodeURIComponent(name)}`, { method: 'PUT', body: json({ value }) }),
  deleteSecret: (name: string, force = false) =>
    call<{ deleted: string }>(`/api/py/workflow-secrets/${encodeURIComponent(name)}${force ? '?force=true' : ''}`, { method: 'DELETE' }),

  hook: (id: string) => call<HookInfo>(`/api/py/workflows/${id}/hook`),
  createHook: (id: string) => call<HookInfo>(`/api/py/workflows/${id}/hook`, { method: 'POST' }),
  deleteHook: (id: string) => call<HookInfo>(`/api/py/workflows/${id}/hook`, { method: 'DELETE' }),

  schedule: (id: string) => call<{ schedule: ScheduleInfo | null }>(`/api/py/workflows/${id}/schedule`),
  setSchedule: (id: string, enabled: boolean) =>
    call<{ schedule: ScheduleInfo | null }>(`/api/py/workflows/${id}/schedule`, { method: 'PUT', body: json({ enabled }) }),

  tables: () => call<{ items: TableInfo[]; can_edit: boolean; max_rows: number }>('/api/py/workflow-tables'),
  tableRows: (name: string) => call<{ items: TableRow[] }>(`/api/py/workflow-tables/${encodeURIComponent(name)}/rows`),
  deleteTable: (name: string) => call<{ deleted: string }>(`/api/py/workflow-tables/${encodeURIComponent(name)}`, { method: 'DELETE' }),

  uploadFile: async (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return call<{ file_id: string; name: string; size: number }>('/api/py/workflow-files', { method: 'POST', body: form }, 'Upload failed')
  },
}

/** Download a file the API serves (exported PDFs, large step outputs) as the signed-in user. */
export async function downloadFromApi(path: string, filename: string): Promise<void> {
  const res = await apiFetch(path)
  if (!res.ok) throw new Error(await apiError(res, 'Download failed'))
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

/**
 * Follow a run's events (SSE) until it finishes. Uses fetch rather than EventSource so the
 * request carries the auth and workspace headers; on a dropped connection it reconnects
 * with Last-Event-ID, so no event is lost or repeated. Returns a function that stops it.
 */
export function followRun(runId: string, onEvent: (ev: RunEvent) => void, opts: { after?: number; onGiveUp?: () => void } = {}): () => void {
  const controller = new AbortController()
  let lastId = opts.after ?? 0
  let finished = false

  const once = async () => {
    const res = await apiFetch(`/api/py/workflow-runs/${runId}/events`, {
      signal: controller.signal,
      headers: { Accept: 'text/event-stream', 'Last-Event-ID': String(lastId) },
    })
    if (!res.ok || !res.body) throw new Error(await apiError(res, 'Lost the run status'))
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) return
      buffer += decoder.decode(value, { stream: true })
      let cut: number
      while ((cut = buffer.indexOf('\n\n')) !== -1) {
        const block = buffer.slice(0, cut)
        buffer = buffer.slice(cut + 2)
        let type = 'message'
        let data = ''
        let id: number | null = null
        for (const line of block.split('\n')) {
          if (line.startsWith('event: ')) type = line.slice(7)
          else if (line.startsWith('data: ')) data += line.slice(6)
          else if (line.startsWith('id: ')) id = Number(line.slice(4))
        }
        if (!data) continue
        if (id !== null) lastId = id
        const ev = { ...JSON.parse(data), type } as RunEvent
        onEvent(ev)
        if (FINAL_EVENTS.includes(type)) {
          finished = true
          return
        }
      }
    }
  }

  ;(async () => {
    for (let tries = 0; !finished && !controller.signal.aborted && tries < 20; tries++) {
      try {
        await once()
        tries = 0
      } catch {
        if (controller.signal.aborted) break
      }
      if (!finished && !controller.signal.aborted) await new Promise(r => setTimeout(r, 1000 + tries * 500))
    }
    // Never saw the final event (server unreachable): let the caller fetch the run instead
    if (!finished && !controller.signal.aborted) opts.onGiveUp?.()
  })()

  return () => controller.abort()
}
