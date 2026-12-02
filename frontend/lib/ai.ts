'use client'

import { apiError, apiFetch } from '@/lib/api'

// Shapes returned by backend/app/routers/llm_settings.py (Settings → AI models)

export interface AIProvider {
  id: string
  name: string
  protocol: 'anthropic' | 'openai'
  needs_base_url: boolean
  key_url: string
  key_prefix: string
  note: string
  suggested: string[]
}

export interface AIKey {
  id: string
  provider: string
  provider_name: string
  label: string
  base_url: string | null
  hint: string
  readable: boolean
  created_at: string
  updated_at: string
}

/** key_id null: the included models (the server's key). */
export interface AIChoice {
  key_id: string | null
  model: string
}

export interface AIModuleStatus {
  ok: boolean
  description: string
  own_key: boolean
  fallback: boolean
}

export interface AIOverview {
  can_edit: boolean
  encryption_configured: boolean
  platform: { available: boolean; label: string | null }
  providers: AIProvider[]
  modules: { id: string; label: string }[]
  keys: AIKey[]
  default: AIChoice | null
  module_choices: Record<string, AIChoice>
  fallback_to_platform: boolean
  current: Record<string, AIModuleStatus>
  max_keys: number
  updated_at: string | null
}

export interface AIModel {
  id: string
  name: string
}

async function call<T>(path: string, init: RequestInit = {}, fallback = 'Something went wrong'): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  const res = await apiFetch(path, { ...init, headers })
  if (!res.ok) throw new Error(await apiError(res, fallback))
  return (await res.json()) as T
}

export const aiApi = {
  overview: () => call<AIOverview>('/api/py/ai', {}, 'Could not load AI settings'),
  saveSettings: (body: { default: AIChoice | null; module_choices: Record<string, AIChoice | null>; fallback_to_platform: boolean }) =>
    call<AIOverview>('/api/py/ai/settings', { method: 'PUT', body: JSON.stringify(body) }, 'Could not save'),
  addKey: (body: { provider: string; api_key: string; label?: string; base_url?: string }) =>
    call<{ key: AIKey; models: AIModel[]; warning: string | null; overview: AIOverview }>(
      '/api/py/ai/keys', { method: 'POST', body: JSON.stringify(body) }, 'Could not add the key'),
  updateKey: (id: string, body: { label?: string; api_key?: string; base_url?: string }) =>
    call<{ key: AIKey; warning: string | null; overview: AIOverview }>(
      `/api/py/ai/keys/${id}`, { method: 'PATCH', body: JSON.stringify(body) }, 'Could not update the key'),
  deleteKey: (id: string) => call<AIOverview>(`/api/py/ai/keys/${id}`, { method: 'DELETE' }, 'Could not remove the key'),
  models: (id: string, refresh = false) =>
    call<{ models: AIModel[]; suggested: string[]; error: string | null }>(
      `/api/py/ai/keys/${id}/models${refresh ? '?refresh=true' : ''}`, {}, 'Could not load models'),
  test: (id: string, model = '') =>
    call<{ ok: boolean; error?: string; models?: number; reply?: string | null; ms?: number }>(
      `/api/py/ai/keys/${id}/test`, { method: 'POST', body: JSON.stringify({ model }) }, 'Could not test the key'),
}

// Models per key, shared by the settings page and the Prompt library while the page is open
const modelCache = new Map<string, Promise<AIModel[]>>()

export function keyModels(id: string): Promise<AIModel[]> {
  if (!modelCache.has(id)) {
    const p = aiApi.models(id).then(r => {
      const ids = new Set(r.models.map(m => m.id))
      return [...r.models, ...r.suggested.filter(s => !ids.has(s)).map(s => ({ id: s, name: s }))]
    })
    p.catch(() => modelCache.delete(id))
    modelCache.set(id, p)
  }
  return modelCache.get(id)!
}

export function forgetKeyModels(id?: string) {
  if (id) modelCache.delete(id)
  else modelCache.clear()
}
