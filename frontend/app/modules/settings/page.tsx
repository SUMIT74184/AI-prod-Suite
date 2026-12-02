'use client'

import { Suspense } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useUser } from '@clerk/nextjs'
import { BarChart3, Bell, Cpu, CreditCard, KeyRound, Palette, Plug, ShieldCheck, User, Users } from 'lucide-react'
import { ModuleHeader, MonoLabel, ui } from '@/components/workspace/kit'
import MembersPanel from '@/components/settings/members-panel'
import NotificationsPanel from '@/components/settings/notifications-panel'
import UsagePanel from '@/components/settings/usage-panel'
import BillingPanel from '@/components/settings/billing-panel'
import ParentalPanel from '@/components/settings/parental-panel'
import AppearancePanel from '@/components/settings/appearance-panel'
import IntegrationsPanel from '@/components/settings/integrations-panel'
import AIPanel from '@/components/settings/ai-panel'
import TokensPanel from '@/components/settings/tokens-panel'
import { useWorkspace } from '@/lib/workspace'
import { cn } from '@/lib/utils'

// Grouped like a dashboard sidebar: you, the workspace, and what it connects to
const NAV = [
  { id: 'account', icon: User, label: 'Account', group: 'You' },
  { id: 'appearance', icon: Palette, label: 'Appearance', group: 'You' },
  { id: 'tokens', icon: KeyRound, label: 'Access tokens', group: 'You' },
  { id: 'members', icon: Users, label: 'Members', group: 'Workspace' },
  { id: 'ai', icon: Cpu, label: 'AI models', group: 'Workspace' },
  { id: 'usage', icon: BarChart3, label: 'Usage', group: 'Workspace' },
  { id: 'billing', icon: CreditCard, label: 'Billing', group: 'Workspace' },
  { id: 'parental', icon: ShieldCheck, label: 'Parental controls', group: 'Workspace' },
  { id: 'notifications', icon: Bell, label: 'Notifications', group: 'Connections' },
  { id: 'integrations', icon: Plug, label: 'Integrations', group: 'Connections' },
] as const
const GROUPS = ['You', 'Workspace', 'Connections'] as const

type Tab = (typeof NAV)[number]['id']

function AccountPanel() {
  const { user } = useUser()
  return (
    <div className="space-y-6">
      <section className="ws-panel p-6">
        <MonoLabel index="01">Account</MonoLabel>
        <h2 className="mb-6 mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">Profile Information</h2>
        <div className="space-y-5">
          <div>
            <label className={cn(ui.mono, 'mb-2 block')}>Display Name</label>
            <input
              type="text"
              value={user?.fullName || user?.username || ''}
              disabled
              readOnly
              className="ws-field h-10 w-full max-w-md px-3.5 text-[14px]"
            />
          </div>
          <div>
            <label className={cn(ui.mono, 'mb-2 block')}>Email Address</label>
            <input
              type="email"
              value={user?.primaryEmailAddress?.emailAddress || ''}
              disabled
              readOnly
              className="ws-field h-10 w-full max-w-md px-3.5 text-[14px]"
            />
            <p className="mt-2 text-[12px] text-gray-600">
              Your name and email are managed in your account menu (your avatar in the top bar). Workspace invites are matched to this
              email once it&apos;s verified.
            </p>
          </div>
        </div>
      </section>

      {/* Danger Zone */}
      <section className="rounded-2xl border border-red-400/15 bg-red-500/[0.03] p-6">
        <div className="flex items-center gap-2.5 font-mono text-[10.5px] uppercase tracking-[0.16em] text-red-300/80">
          <span className="h-1.5 w-1.5 rounded-full bg-red-400" />
          Danger Zone
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-4">
          <p className="max-w-md text-[13.5px] leading-relaxed text-gray-400">
            Permanently delete your account and all associated data. This action cannot be undone.
          </p>
          <button className={ui.btnDanger}>Delete Account</button>
        </div>
      </section>
    </div>
  )
}

function Settings() {
  const params = useSearchParams()
  const { current } = useWorkspace()
  const requested = params.get('tab')
  const tab: Tab = NAV.some(n => n.id === requested) ? (requested as Tab) : 'account'

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--ws-surface-0a0a0a)]">
      <ModuleHeader
        index="S.00"
        section="Configuration"
        title="Settings"
        description={current ? `Your account, and the ${current.name} workspace.` : 'Manage your account settings and preferences.'}
      />

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto grid max-w-5xl grid-cols-1 gap-8 px-6 py-10 md:grid-cols-[210px_1fr]">
          <nav aria-label="Settings sections">
            {GROUPS.map(group => (
              <div key={group} className="mb-4">
                <p className="mb-1 px-3 text-[11.5px] font-medium text-gray-500">{group}</p>
                <div className="space-y-px">
                  {NAV.filter(n => n.group === group).map(item => {
                    const active = item.id === tab
                    return (
                      <Link
                        key={item.id}
                        href={`/modules/settings?tab=${item.id}`}
                        aria-current={active ? 'page' : undefined}
                        className={cn(
                          'flex h-8 w-full items-center gap-2.5 rounded-lg px-3 text-[13.5px] transition-colors',
                          active ? 'bg-[var(--ws-overlay)]/[0.07] text-[var(--ws-ink)]' : 'text-gray-400 hover:bg-[var(--ws-overlay)]/[0.04] hover:text-[var(--ws-ink)]'
                        )}
                      >
                        <item.icon className={cn('h-4 w-4', active ? 'text-[var(--ws-accent-soft)]' : 'text-gray-500')} strokeWidth={1.75} />
                        {item.label}
                      </Link>
                    )
                  })}
                </div>
              </div>
            ))}
          </nav>

          <div>
            {tab === 'account' && <AccountPanel />}
            {/* Keyed by workspace so the panels reload if it changes */}
            {tab === 'members' && <MembersPanel key={current?.id} />}
            {tab === 'notifications' && <NotificationsPanel key={current?.id} />}
            {tab === 'appearance' && <AppearancePanel />}
            {tab === 'usage' && <UsagePanel key={current?.id} />}
            {tab === 'billing' && <BillingPanel key={current?.id} />}
            {tab === 'parental' && <ParentalPanel />}
            {tab === 'integrations' && <IntegrationsPanel key={current?.id} />}
            {tab === 'ai' && <AIPanel key={current?.id} />}
            {tab === 'tokens' && <TokensPanel key={current?.id} />}
          </div>
        </div>
      </div>
    </div>
  )
}

export default function SettingsPage() {
  return (
    <Suspense>
      <Settings />
    </Suspense>
  )
}
