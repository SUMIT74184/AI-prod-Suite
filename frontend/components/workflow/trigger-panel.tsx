'use client'

import { confirmAction } from '@/components/feedback/dialogs'

import { useEffect, useState } from 'react'
import { Check, Copy, Loader2, Pause, Play, RefreshCw, Webhook, Clock, AlertTriangle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ui } from '@/components/workspace/kit'
import { workflowsApi } from '@/lib/workflows/api'
import type { HookInfo, ScheduleInfo } from '@/lib/workflows/types'

/**
 * Settings that live outside the definition: the webhook URL and the running schedule.
 * Both act on the published version, so the panel says when the draft differs.
 */
export default function TriggerPanel({ blockType, workflowId, publishedVersion, dirty, canEdit, config }: {
  blockType: string
  workflowId: string | null
  publishedVersion: number | null
  dirty: boolean
  canEdit: boolean
  config: Record<string, unknown>
}) {
  if (blockType !== 'trigger.webhook' && blockType !== 'trigger.schedule') return null
  if (!workflowId) {
    return <Note>Save the workflow to set up its {blockType === 'trigger.webhook' ? 'webhook URL' : 'schedule'}.</Note>
  }
  return blockType === 'trigger.webhook'
    ? <WebhookSettings workflowId={workflowId} publishedVersion={publishedVersion} dirty={dirty} canEdit={canEdit} signed={!!config.require_signature} />
    : <ScheduleSettings workflowId={workflowId} publishedVersion={publishedVersion} dirty={dirty} canEdit={canEdit} />
}

function WebhookSettings({ workflowId, publishedVersion, dirty, canEdit, signed }: {
  workflowId: string; publishedVersion: number | null; dirty: boolean; canEdit: boolean; signed: boolean
}) {
  const [hook, setHook] = useState<HookInfo | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  useEffect(() => {
    workflowsApi.hook(workflowId).then(setHook).catch(e => setError(e.message))
  }, [workflowId])

  const act = async (fn: () => Promise<HookInfo>) => {
    setBusy(true)
    setError(null)
    try {
      setHook(await fn())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  const copy = (text: string, what: string) => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopied(what)
      setTimeout(() => setCopied(null), 1500)
    })
  }

  const curl = hook?.url
    ? `curl -X POST '${hook.url}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"hello": "world"}'` +
      (signed ? ` \\\n  -H "X-Signature-256: sha256=$(printf '%s' '{"hello": "world"}' | openssl dgst -sha256 -hmac "$KEY" | cut -d' ' -f2)"` : '')
    : ''

  return (
    <Section icon={<Webhook className="h-3.5 w-3.5" />} title="Webhook URL">
      <VersionNote publishedVersion={publishedVersion} dirty={dirty} what="Calls start" />
      {!hook ? (
        <Loader2 className="h-4 w-4 animate-spin text-gray-500" />
      ) : hook.url ? (
        <>
          <p className="text-[11.5px] text-amber-200/90">Copy it now: it won’t be shown again. Anyone with the URL can start this workflow.</p>
          <div className="flex items-center gap-1.5">
            <code className="min-w-0 flex-1 truncate rounded-lg bg-[var(--ws-surface-070708)]/40 px-2 py-1.5 font-mono text-[11px] text-gray-200" title={hook.url}>{hook.url}</code>
            <button onClick={() => copy(hook.url!, 'url')} className={ui.iconBtn} aria-label="Copy URL">
              {copied === 'url' ? <Check className="h-3.5 w-3.5 text-emerald-300" /> : <Copy className="h-3.5 w-3.5" />}
            </button>
          </div>
          <div className="relative">
            <pre className="overflow-x-auto rounded-lg bg-[var(--ws-surface-070708)]/40 p-2 font-mono text-[10.5px] leading-relaxed text-gray-400">{curl}</pre>
            <button onClick={() => copy(curl, 'curl')} className="absolute right-1 top-1 rounded p-1 text-gray-500 hover:text-[var(--ws-ink)]" aria-label="Copy example">
              {copied === 'curl' ? <Check className="h-3 w-3 text-emerald-300" /> : <Copy className="h-3 w-3" />}
            </button>
          </div>
        </>
      ) : hook.enabled ? (
        <p className="text-[12px] text-gray-400">
          On · URL ending <span className="font-mono text-gray-200">…{hook.token_hint}</span>
          {hook.last_called_at ? ` · last called ${new Date(hook.last_called_at).toLocaleString()}` : ' · not called yet'}
        </p>
      ) : (
        <p className="text-[12px] text-gray-500">No URL yet.</p>
      )}
      {signed && <p className="text-[11px] leading-snug text-gray-500">Callers must send <span className="font-mono">X-Signature-256: sha256=&lt;HMAC-SHA256 of the body&gt;</span>, keyed with the signing secret.</p>}
      {canEdit && hook && (
        <div className="flex gap-2">
          <button disabled={busy} onClick={() => act(() => workflowsApi.createHook(workflowId))} className={cn(ui.btnOutline, 'h-8 flex-1 px-3 text-[12px]')}>
            {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
            {hook.enabled ? 'New URL' : 'Create URL'}
          </button>
          {hook.enabled && (
            <button disabled={busy} onClick={async () => { if (await confirmAction('Turn the webhook off? Calls to its URL will fail.')) await act(() => workflowsApi.deleteHook(workflowId)) }} className={cn(ui.btnDanger, 'h-8 px-3 text-[12px]')}>
              Turn off
            </button>
          )}
        </div>
      )}
      {error && <p className="text-[11.5px] text-red-300">{error}</p>}
    </Section>
  )
}

function ScheduleSettings({ workflowId, publishedVersion, dirty, canEdit }: {
  workflowId: string; publishedVersion: number | null; dirty: boolean; canEdit: boolean
}) {
  const [state, setState] = useState<{ schedule: ScheduleInfo | null } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    workflowsApi.schedule(workflowId).then(setState).catch(e => setError(e.message))
  }, [workflowId, publishedVersion])

  const toggle = async (enabled: boolean) => {
    setBusy(true)
    setError(null)
    try {
      setState(await workflowsApi.setSchedule(workflowId, enabled))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  const s = state?.schedule
  return (
    <Section icon={<Clock className="h-3.5 w-3.5" />} title="Schedule">
      <VersionNote publishedVersion={publishedVersion} dirty={dirty} what="Scheduled runs use" />
      {!state ? (
        <Loader2 className="h-4 w-4 animate-spin text-gray-500" />
      ) : !s ? (
        <p className="text-[12px] text-gray-500">Not running. Publish this version to start the schedule.</p>
      ) : (
        <>
          <p className="text-[12px] text-gray-300">
            <span className="font-mono text-gray-200">{s.cron}</span> · {s.timezone} · {s.enabled ? <span className="text-emerald-300">on</span> : <span className="text-amber-300">paused</span>}
          </p>
          {s.enabled && s.upcoming.length > 0 && (
            <ul className="space-y-0.5 text-[11.5px] text-gray-400">
              {s.upcoming.map(t => <li key={t}>{new Date(t).toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</li>)}
            </ul>
          )}
          {s.last_run_at && <p className="text-[11px] text-gray-500">Last run {new Date(s.last_run_at).toLocaleString()}</p>}
          {s.last_error && <p className="flex gap-1.5 text-[11.5px] text-amber-200"><AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />{s.last_error}</p>}
          {canEdit && (
            <button disabled={busy} onClick={() => toggle(!s.enabled)} className={cn(ui.btnOutline, 'h-8 w-full px-3 text-[12px]')}>
              {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : s.enabled ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
              {s.enabled ? 'Pause' : 'Resume'}
            </button>
          )}
        </>
      )}
      {error && <p className="text-[11.5px] text-red-300">{error}</p>}
    </Section>
  )
}

function VersionNote({ publishedVersion, dirty, what }: { publishedVersion: number | null; dirty: boolean; what: string }) {
  if (!publishedVersion) return <p className="text-[11.5px] text-amber-200/90">Not published yet. {what} the published version.</p>
  return <p className="text-[11.5px] text-gray-500">{what} version {publishedVersion}.{dirty ? ' You have unpublished changes.' : ''}</p>
}

function Section({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-2.5 rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] p-3">
      <p className="flex items-center gap-1.5 text-[12.5px] text-[var(--ws-ink)]">{icon}{title}</p>
      {children}
    </div>
  )
}

function Note({ children }: { children: React.ReactNode }) {
  return <p className="rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] px-3 py-2 text-[12px] text-gray-500">{children}</p>
}
