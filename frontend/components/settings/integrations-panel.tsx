'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { ArrowRight, Loader2 } from 'lucide-react'
import type { ReactNode } from 'react'
import { BrandTile } from '@/components/brand-icons'
import { cn } from '@/lib/utils'
import { MonoLabel, StatusDot, ui } from '@/components/workspace/kit'
import { apiFetch } from '@/lib/api'
import { ChannelLogo, PROVIDERS, type Kind } from '@/components/settings/notifications-panel'

interface Channel {
  kind: Kind
  enabled: boolean
  last_error: string | null
}
interface GitHubStatus {
  configured: boolean
  installations: { suspended: boolean }[]
}

const BLURBS: Record<Kind, string> = {
  slack: 'Post finished reviews, research reports and workflow runs to a Slack channel.',
  discord: 'Send the same updates to a Discord channel.',
  teams: 'Post updates to a Microsoft Teams channel through a Teams workflow.',
  webhook: 'Send each event as JSON to Zapier, Make, n8n or your own service.',
}

type Tone = 'idle' | 'done' | 'error'

function Card({
  logo,
  name,
  blurb,
  status,
  href,
  action,
  extra,
}: {
  logo: ReactNode
  name: string
  blurb: string
  status: { tone: Tone; text: string } | null
  href: string
  action: string
  extra?: ReactNode
}) {
  return (
    <div className={cn(ui.card, 'flex flex-col p-5')}>
      <div className="flex items-start justify-between gap-3">
        {logo}
        {status ? (
          <span className="flex items-center gap-1.5 text-[12px] text-gray-400">
            <StatusDot tone={status.tone} /> {status.text}
          </span>
        ) : (
          <Loader2 className="h-3.5 w-3.5 animate-spin text-gray-600" />
        )}
      </div>
      <p className="mt-4 text-[15px] text-[var(--ws-ink)]">{name}</p>
      <p className="mt-1 flex-1 text-[13px] leading-relaxed text-gray-400">{blurb}</p>
      {extra}
      <Link href={href} className={cn(ui.btnOutline, 'mt-4 self-start')}>
        {action} <ArrowRight className="h-3.5 w-3.5" />
      </Link>
    </div>
  )
}

/** Catalog of everything a workspace can connect to; each card links to where it's set up. */
export default function IntegrationsPanel() {
  const [channels, setChannels] = useState<Channel[] | null>(null)
  const [github, setGithub] = useState<GitHubStatus | null | 'error'>(null)

  useEffect(() => {
    apiFetch('/api/py/notifications')
      .then(r => (r.ok ? r.json() : { channels: [] }))
      .then(d => setChannels(d.channels ?? []))
      .catch(() => setChannels([]))
    apiFetch('/api/py/github/status')
      .then(r => (r.ok ? r.json() : 'error'))
      .then(setGithub)
      .catch(() => setGithub('error'))
  }, [])

  const channelStatus = (kind: Kind) => {
    if (!channels) return null
    const c = channels.find(x => x.kind === kind)
    if (!c) return { tone: 'idle' as Tone, text: 'Not connected' }
    if (c.last_error) return { tone: 'error' as Tone, text: 'Failing' }
    if (!c.enabled) return { tone: 'idle' as Tone, text: 'Paused' }
    return { tone: 'done' as Tone, text: 'Connected' }
  }

  const ghStatus = (): { tone: Tone; text: string } | null => {
    if (github === null) return null
    if (github === 'error') return { tone: 'error', text: 'Unavailable' }
    if (!github.configured) return { tone: 'idle', text: 'Not set up' }
    const active = github.installations.filter(i => !i.suspended).length
    return active ? { tone: 'done', text: `${active} account${active > 1 ? 's' : ''} linked` } : { tone: 'idle', text: 'Not connected' }
  }

  return (
    <div className="space-y-6">
      <section className="ws-panel p-6">
        <MonoLabel index="01">Integrations</MonoLabel>
        <h2 className="mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">Connect other apps</h2>
        <p className="mt-1 text-[13px] text-gray-500">
          Connections belong to this workspace and are shared by its members. Only owners can add or change them.
        </p>
      </section>

      <div>
        <p className="mb-3 text-[12.5px] text-gray-500">Code</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Card
            logo={<BrandTile brand="github" />}
            name="GitHub"
            blurb="Review every pull request automatically and comment on the lines that matter."
            status={ghStatus()}
            href="/modules/code-reviewer/github"
            action="Manage"
          />
        </div>
      </div>

      <div>
        <p className="mb-3 text-[12.5px] text-gray-500">Messages and automation</p>
        <div className="grid gap-3 sm:grid-cols-2">
          {PROVIDERS.map(p => {
            const status = channelStatus(p.kind)
            return (
              <Card
                key={p.kind}
                logo={<ChannelLogo kind={p.kind} />}
                extra={
                  p.kind === 'webhook' ? (
                    <p className="mt-3 flex items-center gap-2 text-[12px] text-gray-500">
                      Works with
                      <BrandTile brand="zapier" size="sm" />
                      <BrandTile brand="make" size="sm" />
                      <BrandTile brand="n8n" size="sm" />
                    </p>
                  ) : undefined
                }
                name={p.name}
                blurb={BLURBS[p.kind]}
                status={status}
                href={`/modules/settings?tab=notifications#channel-${p.kind}`}
                action={status?.text === 'Not connected' ? 'Connect' : 'Manage'}
              />
            )
          })}
        </div>
      </div>
    </div>
  )
}
