'use client'

import { confirmAction } from '@/components/feedback/dialogs'

import { FormEvent, useCallback, useEffect, useState } from 'react'
import { formatDistanceToNow } from 'date-fns'
import { AlertTriangle, Check, Loader2, Lock, Send, Trash2, Webhook } from 'lucide-react'
import { BrandTile } from '@/components/brand-icons'
import { cn } from '@/lib/utils'
import { MonoLabel, StatusDot, ui } from '@/components/workspace/kit'
import { apiError, apiFetch } from '@/lib/api'

// Shapes returned by backend/app/routers/notifications.py
export type Kind = 'slack' | 'discord' | 'teams' | 'webhook'

interface Channel {
  kind: Kind
  url_hint: string
  events: string[]
  enabled: boolean
  last_sent_at: string | null
  last_error: string | null
  updated_at: string
}

interface EventInfo {
  key: string
  label: string
  available: boolean
}

interface Settings {
  configured: boolean
  can_edit: boolean
  events: EventInfo[]
  channels: Channel[]
}

export const PROVIDERS: { kind: Kind; name: string; placeholder: string; help: string }[] = [
  {
    kind: 'slack',
    name: 'Slack',
    placeholder: 'https://hooks.slack.com/services/…',
    help: 'In Slack: create an app → Incoming Webhooks → Add New Webhook to Workspace, pick a channel, copy the URL.',
  },
  {
    kind: 'discord',
    name: 'Discord',
    placeholder: 'https://discord.com/api/webhooks/…',
    help: 'In Discord: Server Settings → Integrations → Webhooks → New Webhook, pick a channel, Copy Webhook URL.',
  },
  {
    kind: 'teams',
    name: 'Microsoft Teams',
    placeholder: 'https://….logic.azure.com/workflows/…/triggers/manual/paths/invoke?…',
    help: 'In Teams: open the channel → ••• → Workflows → "Post to a channel when a webhook request is received", finish the steps, copy the URL it gives you.',
  },
  {
    kind: 'webhook',
    name: 'Webhook',
    placeholder: 'https://your-service.example.com/hooks/prodsuite',
    help: 'Any public HTTPS address. Each event is sent as a JSON POST with event, title, text, url and fields. Works with Zapier, Make, n8n or your own service.',
  },
]

/** The service's real logo; a generic webhook gets a plain webhook symbol. */
export function ChannelLogo({ kind, size = 'md' }: { kind: Kind; size?: 'sm' | 'md' | 'lg' }) {
  if (kind !== 'webhook') return <BrandTile brand={kind} size={size} />
  return (
    <span
      className={cn(
        'flex shrink-0 items-center justify-center border border-[var(--ws-line)]/[0.1] bg-[var(--ws-overlay)]/[0.04] text-gray-300',
        size === 'sm' ? 'h-7 w-7 rounded-md' : size === 'lg' ? 'h-12 w-12 rounded-2xl' : 'h-9 w-9 rounded-lg'
      )}
      title="Webhook"
    >
      <Webhook className={size === 'lg' ? 'h-6 w-6' : 'h-[18px] w-[18px]'} strokeWidth={1.75} />
    </span>
  )
}

function ChannelCard({
  provider,
  channel,
  events,
  canEdit,
  configured,
  onChanged,
}: {
  provider: (typeof PROVIDERS)[number]
  channel: Channel | undefined
  events: EventInfo[]
  canEdit: boolean
  configured: boolean
  onChanged: () => Promise<void>
}) {
  const defaults = events.filter(e => e.available).map(e => e.key)
  const [url, setUrl] = useState('')
  const [selected, setSelected] = useState<string[]>(channel?.events ?? defaults)
  const [enabled, setEnabled] = useState(channel?.enabled ?? true)
  const [busy, setBusy] = useState<'save' | 'test' | 'delete' | null>(null)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  // Reset the form when the saved channel changes (after save or delete)
  useEffect(() => {
    setSelected(channel?.events ?? events.filter(e => e.available).map(e => e.key))
    setEnabled(channel?.enabled ?? true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [channel?.updated_at, channel === undefined, events.length])

  const dirty =
    url.trim() !== '' ||
    (channel !== undefined &&
      (enabled !== channel.enabled || [...selected].sort().join() !== [...channel.events].sort().join()))

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setBusy('save')
    setMessage(null)
    try {
      const res = await apiFetch(`/api/py/notifications/channels/${provider.kind}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ webhook_url: url.trim() || null, events: selected, enabled }),
      })
      if (!res.ok) {
        setMessage({ ok: false, text: await apiError(res, 'Could not save') })
        return
      }
      setUrl('')
      setMessage({ ok: true, text: 'Saved.' })
      await onChanged()
    } catch {
      setMessage({ ok: false, text: 'Could not reach the server.' })
    } finally {
      setBusy(null)
    }
  }

  const test = async () => {
    setBusy('test')
    setMessage(null)
    try {
      const res = await apiFetch(`/api/py/notifications/channels/${provider.kind}/test`, { method: 'POST' })
      if (!res.ok) {
        setMessage({ ok: false, text: await apiError(res, 'Could not send the test') })
        return
      }
      const body: { ok: boolean; error: string | null } = await res.json()
      setMessage(body.ok ? { ok: true, text: provider.kind === 'webhook' ? 'Test message delivered.' : `Test message sent. Check your ${provider.name} channel.` } : { ok: false, text: body.error || 'The test failed.' })
      await onChanged()
    } catch {
      setMessage({ ok: false, text: 'Could not reach the server.' })
    } finally {
      setBusy(null)
    }
  }

  const remove = async () => {
    if (!(await confirmAction(`Remove the ${provider.name} webhook? Notifications to it stop immediately.`))) return
    setBusy('delete')
    setMessage(null)
    try {
      const res = await apiFetch(`/api/py/notifications/channels/${provider.kind}`, { method: 'DELETE' })
      if (!res.ok && res.status !== 404) setMessage({ ok: false, text: await apiError(res, 'Could not remove') })
      await onChanged()
    } finally {
      setBusy(null)
    }
  }

  const toggle = (key: string) =>
    setSelected(s => (s.includes(key) ? s.filter(k => k !== key) : [...s, key]))

  const editable = canEdit && configured
  const status = !channel
    ? { tone: 'idle' as const, text: 'Not connected' }
    : channel.last_error
      ? { tone: 'error' as const, text: 'Last delivery failed' }
      : !channel.enabled
        ? { tone: 'idle' as const, text: 'Paused' }
        : { tone: 'done' as const, text: 'Connected' }

  return (
    <form id={`channel-${provider.kind}`} onSubmit={save} className="ws-panel scroll-mt-6 p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <ChannelLogo kind={provider.kind} />
          <div>
          <h3 className="text-[16px] tracking-tight text-[var(--ws-ink)]">{provider.name}</h3>
          <p className="mt-1 flex items-center gap-2 text-[12.5px] text-gray-400">
            <StatusDot tone={status.tone} /> {status.text}
            {channel?.last_sent_at && (
              <span className="text-gray-600">· last sent {formatDistanceToNow(new Date(channel.last_sent_at), { addSuffix: true })}</span>
            )}
          </p>
          </div>
        </div>
        {channel && (
          <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-gray-500" title="The full URL is stored encrypted and never shown">
            <Lock className="h-3 w-3" /> {channel.url_hint}
          </span>
        )}
      </div>

      {channel?.last_error && (
        <p className="mt-3 flex items-start gap-2 rounded-lg border border-red-400/15 bg-red-500/[0.04] px-3 py-2 text-[12.5px] text-red-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {channel.last_error}
        </p>
      )}

      {editable && (
        <div className="mt-5">
          <label htmlFor={`${provider.kind}-url`} className={cn(ui.mono, 'mb-2 block')}>
            Webhook URL
          </label>
          <input
            id={`${provider.kind}-url`}
            type="url"
            value={url}
            autoComplete="off"
            spellCheck={false}
            onChange={e => setUrl(e.target.value)}
            placeholder={channel ? 'Saved. Paste a new URL to replace it.' : provider.placeholder}
            className="ws-field h-10 w-full px-3.5 font-mono text-[12.5px]"
          />
          <p className="mt-2 text-[12px] leading-relaxed text-gray-600">{provider.help}</p>
        </div>
      )}

      <fieldset className="mt-5" disabled={!editable}>
        <legend className={cn(ui.mono, 'mb-2')}>Send a message when</legend>
        <div className="space-y-1.5">
          {events.map(ev => (
            <label
              key={ev.key}
              className={cn(
                'flex items-center gap-2.5 text-[13.5px]',
                ev.available ? 'cursor-pointer text-gray-300' : 'cursor-not-allowed text-gray-600'
              )}
            >
              <input
                type="checkbox"
                className="h-3.5 w-3.5 accent-[var(--ws-accent)]"
                checked={ev.available && selected.includes(ev.key)}
                disabled={!ev.available || !editable}
                onChange={() => toggle(ev.key)}
              />
              {ev.label}
              {!ev.available && <span className={ui.chip}>Coming soon</span>}
            </label>
          ))}
        </div>
        {channel && (
          <label className="mt-4 flex cursor-pointer items-center gap-2.5 text-[13.5px] text-gray-300">
            <input type="checkbox" className="h-3.5 w-3.5 accent-[var(--ws-accent)]" checked={enabled} onChange={e => setEnabled(e.target.checked)} />
            Notifications on
          </label>
        )}
      </fieldset>

      {editable && (
        <div className="mt-6 flex flex-wrap items-center gap-2">
          <button type="submit" disabled={busy !== null || (!channel && !url.trim()) || (!!channel && !dirty)} className={ui.btnPrimary}>
            {busy === 'save' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
            {channel ? 'Save changes' : 'Connect'}
          </button>
          {channel && (
            <>
              <button type="button" onClick={test} disabled={busy !== null || dirty} title={dirty ? 'Save your changes first' : undefined} className={ui.btnOutline}>
                {busy === 'test' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                Send test message
              </button>
              <button type="button" onClick={remove} disabled={busy !== null} className={ui.btnDanger}>
                {busy === 'delete' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                Remove
              </button>
            </>
          )}
        </div>
      )}

      {message && (
        <p role="status" className={cn('mt-3 text-[12.5px]', message.ok ? 'text-emerald-300' : 'text-red-300')}>
          {message.text}
        </p>
      )}
    </form>
  )
}

export default function NotificationsPanel() {
  const [data, setData] = useState<Settings | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const res = await apiFetch('/api/py/notifications')
      if (res.ok) {
        setData(await res.json())
        setError(null)
      } else setError(await apiError(res, 'Could not load notification settings'))
    } catch {
      setError('Could not reach the server.')
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  // Integrations links here as ?tab=notifications#channel-teams
  const loaded = data !== null
  useEffect(() => {
    if (loaded && window.location.hash) document.querySelector(window.location.hash)?.scrollIntoView({ behavior: 'smooth' })
  }, [loaded])

  if (!data) {
    return (
      <section className="ws-panel p-6">
        {error ? <p className="text-[13.5px] text-red-300">{error}</p> : <Loader2 className="h-4 w-4 animate-spin text-gray-500" />}
      </section>
    )
  }

  return (
    <div className="space-y-6">
      <section className="ws-panel p-6">
        <MonoLabel index="01">Notifications</MonoLabel>
        <h2 className="mb-1 mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">Slack, Discord, Teams and webhooks</h2>
        <p className="text-[13px] leading-relaxed text-gray-500">
          Post to a channel when work in this workspace finishes. Settings are shared by everyone in the workspace.
        </p>
        {!data.configured && (
          <p className="mt-4 flex items-start gap-2 rounded-lg border border-amber-400/20 bg-amber-500/[0.05] px-3 py-2 text-[12.5px] text-amber-200">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            Notifications are off on this server: SECRETS_ENCRYPTION_KEY isn&apos;t set. See docs/setup.md.
          </p>
        )}
        {data.configured && !data.can_edit && (
          <p className="mt-4 text-[12.5px] text-gray-500">Only workspace owners can change these settings.</p>
        )}
      </section>

      {PROVIDERS.map(p => (
        <ChannelCard
          key={p.kind}
          provider={p}
          channel={data.channels.find(c => c.kind === p.kind)}
          events={data.events}
          canEdit={data.can_edit}
          configured={data.configured}
          onChanged={load}
        />
      ))}
    </div>
  )
}
