'use client'

// Settings for a "Library prompt" step (backend/app/workflow_engine/blocks/library.py):
// pick a saved prompt, follow its live version or pin one, and fill its {{variables}}.

import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { ArrowUpRight, Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ui } from '@/components/workspace/kit'
import { apiFetch } from '@/lib/api'
import { TemplateText } from '@/components/workflow/config-form'
import { promptVariables } from '@/lib/prompts'

type PromptSummary = { id: string; name: string; latest_version: number; live_version?: number }
type PromptVersion = { version_number: number; system_prompt: string; user_prompt: string; created_at: string | null }
type PromptDetail = PromptSummary & { versions: PromptVersion[] }

export default function LibraryPromptForm({ value, onChange, issues, references, readOnly }: {
  value: Record<string, unknown>
  onChange: (next: Record<string, unknown>) => void
  issues: Record<string, string[]>
  references: string[]
  readOnly?: boolean
}) {
  const promptId = typeof value.prompt_id === 'string' ? value.prompt_id : ''
  const version = typeof value.version === 'number' ? value.version : null
  const variables = (value.variables && typeof value.variables === 'object' ? value.variables : {}) as Record<string, unknown>
  const outputFormat = value.output_format === 'json' ? 'json' : 'text'

  const [prompts, setPrompts] = useState<PromptSummary[] | null>(null)
  const [detail, setDetail] = useState<PromptDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    apiFetch('/api/py/prompt-playground/prompts')
      .then(r => (r.ok ? r.json() : Promise.reject()))
      .then(setPrompts)
      .catch(() => setError('Couldn’t load the Prompt Library.'))
  }, [])

  useEffect(() => {
    setDetail(null)
    if (!promptId) return
    apiFetch(`/api/py/prompt-playground/prompts/${promptId}`)
      .then(r => (r.ok ? r.json() : Promise.reject(r.status)))
      .then(setDetail)
      .catch(status => setError(status === 404 ? 'This prompt was deleted from the library. Choose another one.' : 'Couldn’t load the prompt.'))
  }, [promptId])

  const live = detail ? detail.live_version ?? detail.latest_version : null
  const shown = detail?.versions.find(v => v.version_number === (version ?? live)) ?? null
  const names = useMemo(() => (shown ? promptVariables(shown.system_prompt, shown.user_prompt) : []), [shown])

  const set = (patch: Record<string, unknown>) => onChange({ ...value, ...patch })

  const choosePrompt = (id: string) => {
    const p = prompts?.find(x => x.id === id)
    setError(null)
    // Keep values for variables with the same name; a new prompt starts on its live version
    set({ prompt_id: id, prompt_name: p?.name ?? '', version: null })
  }

  const label = (text: string) => <label className={cn(ui.mono, 'mb-1.5 block')}>{text}</label>

  return (
    <div className="space-y-4">
      <div>
        {label('Prompt')}
        {prompts === null && !error ? (
          <p className="flex items-center gap-2 text-[12px] text-gray-500"><Loader2 className="h-3 w-3 animate-spin" /> Loading the library…</p>
        ) : (
          <select disabled={readOnly} value={promptId} onChange={e => choosePrompt(e.target.value)} className="ws-field h-9 w-full px-2.5 text-[13px]">
            <option value="">Choose a saved prompt…</option>
            {prompts?.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        )}
        {prompts?.length === 0 && (
          <p className="mt-1 text-[11px] text-gray-500">The library is empty. Save a prompt in the Prompt Library first.</p>
        )}
        {error && <p className="mt-1 text-[11.5px] text-red-300">{error}</p>}
        {issues.prompt_id?.map((m, i) => <p key={i} className="mt-1 text-[11.5px] text-red-300">{m}</p>)}
      </div>

      {detail && (
        <>
          <div>
            {label('Version')}
            <select
              disabled={readOnly}
              value={version === null ? '' : String(version)}
              onChange={e => set({ version: e.target.value ? parseInt(e.target.value) : null })}
              className="ws-field h-9 w-full px-2.5 text-[13px]"
            >
              <option value="">Live (now v{live})</option>
              {[...detail.versions].reverse().map(v => (
                <option key={v.version_number} value={v.version_number}>Always v{v.version_number}</option>
              ))}
            </select>
            <p className="mt-1 text-[11px] leading-snug text-gray-600">
              {version === null
                ? 'Follows the library: when someone makes another version live, this step uses it from the next run.'
                : `Pinned: this step keeps using v${version} even when the prompt changes.`}
            </p>
          </div>

          {shown && (
            <div className="rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] p-3">
              <p className={cn(ui.mono, 'mb-1.5')}>v{shown.version_number} · what will be sent</p>
              {shown.system_prompt && <p className="mb-1.5 line-clamp-3 whitespace-pre-wrap text-[11.5px] leading-snug text-gray-500">{shown.system_prompt}</p>}
              <p className="line-clamp-5 whitespace-pre-wrap text-[12px] leading-snug text-gray-300">{shown.user_prompt}</p>
            </div>
          )}

          <div>
            {label(names.length ? `Variables · ${names.length}` : 'Variables')}
            {names.length === 0 ? (
              <p className="text-[11.5px] text-gray-500">This version has no {'{{variables}}'}; it is sent as it is.</p>
            ) : (
              <div className="space-y-3">
                {names.map(name => (
                  <div key={name}>
                    <p className="mb-1 font-mono text-[11.5px] text-[var(--ws-accent-soft)]">{`{{${name}}}`}</p>
                    <TemplateText
                      value={typeof variables[name] === 'string' ? (variables[name] as string) : ''}
                      onChange={v => set({ variables: { ...variables, [name]: v } })}
                      multiline={false}
                      template
                      references={references}
                      readOnly={readOnly}
                    />
                  </div>
                ))}
                <p className="text-[11px] leading-snug text-gray-600">
                  Use a fixed value or insert a reference such as {'{{trigger.text}}'}. Values are put into the prompt as they are.
                </p>
              </div>
            )}
            {issues.variables?.map((m, i) => <p key={i} className="mt-1 text-[11.5px] text-red-300">{m}</p>)}
          </div>

          <div>
            {label('Output format')}
            <select disabled={readOnly} value={outputFormat} onChange={e => set({ output_format: e.target.value })} className="ws-field h-9 w-full px-2.5 text-[13px]">
              <option value="text">Text</option>
              <option value="json">JSON object</option>
            </select>
          </div>

          <Link href={`/modules/prompts?prompt=${detail.id}`} target="_blank" className="inline-flex items-center gap-1 text-[12px] text-[var(--ws-accent-soft)] hover:underline">
            Open in Prompt Library <ArrowUpRight className="h-3 w-3" />
          </Link>
          <p className="text-[11px] leading-snug text-gray-600">Runs on the workspace’s workflow model (Settings → AI models), not the model chosen in the library.</p>
        </>
      )}
    </div>
  )
}
