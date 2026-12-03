'use client'

import Link from 'next/link'
import { ArrowUpRight, BookOpen, Library, Users } from 'lucide-react'
import { BrandTile } from '@/components/brand-icons'
import { cn } from '@/lib/utils'
import { ModuleHeader, MonoLabel, ui } from '@/components/workspace/kit'
import { MODULES, type NavModule } from '@/components/layout/nav'

// The Prompt Library lives in the top bar rather than in MODULES, but it gets a guide like the others
const DOC_MODULES: NavModule[] = [
  ...MODULES,
  { id: 'prompts', href: '/modules/prompts', label: 'Prompt Library', blurb: 'Write, test and version prompts across models', icon: Library },
]

// Each module's guide: app/modules/<module>/docs/page.tsx. A module without one links to the module itself
const GUIDES: Record<string, string> = {
  'research-assistant': '/modules/research-assistant/docs',
  'code-reviewer': '/modules/code-reviewer/docs',
  'web-research-agent': '/modules/web-research-agent/docs',
  'workflow-automation': '/modules/workflow-automation/docs',
  'prompts': '/modules/prompts/docs',
}

const WORKSPACE_TOPICS = [
  { href: '/modules/settings?tab=members', icon: <Users className="h-4 w-4 text-gray-400" strokeWidth={1.75} />, title: 'Team workspaces', body: 'Create a team workspace, invite people by email, and give each one a role.' },
  { href: '/modules/settings?tab=integrations', icon: <span className="flex gap-1.5"><BrandTile brand="slack" size="sm" /><BrandTile brand="discord" size="sm" /><BrandTile brand="teams" size="sm" /></span>, title: 'Slack, Discord & Teams', body: 'Get a message when a PR review is posted or a research report finishes.' },
  { href: '/modules/code-reviewer/github', icon: <BrandTile brand="github" size="sm" />, title: 'GitHub pull requests', body: 'Connect repositories so every pull request is reviewed automatically.' },
]

export default function DocsHome() {
  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--ws-surface-0a0a0a)]">
      <ModuleHeader index="D.00" section="Documentation" title="Docs" description="How each part of ProdSuite works" />
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-5xl space-y-10 px-6 py-10">
          <section>
            <MonoLabel index="01">Modules</MonoLabel>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              {DOC_MODULES.map(m => {
                const Icon = m.icon
                const guide = GUIDES[m.id]
                return (
                  <Link key={m.id} href={guide || m.href} className={cn(ui.card, 'group flex items-start gap-4 p-5 transition-colors hover:border-[var(--ws-line)]/[0.14] hover:bg-[var(--ws-overlay)]/[0.035]')}>
                    <Icon className="mt-0.5 h-5 w-5 shrink-0 text-[var(--ws-accent-soft)]" strokeWidth={1.75} />
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2 text-[15px] text-[var(--ws-ink)]">
                        {m.label}
                        {guide && <span className="rounded-full border border-emerald-400/25 px-2 py-px text-[10.5px] text-emerald-300">Full guide</span>}
                      </span>
                      <span className="mt-1 block text-[13px] text-gray-400">{m.blurb}</span>
                      <span className="mt-3 inline-flex items-center gap-1 text-[12.5px] text-gray-500 group-hover:text-gray-200">
                        {guide ? 'Read the guide' : 'Open the module'} <ArrowUpRight className="h-3.5 w-3.5" />
                      </span>
                    </span>
                  </Link>
                )
              })}
            </div>
          </section>

          <section>
            <MonoLabel index="02">Workspace</MonoLabel>
            <div className="mt-4 grid gap-3 md:grid-cols-3">
              {WORKSPACE_TOPICS.map(t => (
                <Link key={t.href} href={t.href} className={cn(ui.card, 'p-5 transition-colors hover:border-[var(--ws-line)]/[0.14] hover:bg-[var(--ws-overlay)]/[0.035]')}>
                  {t.icon}
                  <p className="mt-3 text-[14.5px] text-[var(--ws-ink)]">{t.title}</p>
                  <p className="mt-1 text-[13px] leading-relaxed text-gray-400">{t.body}</p>
                </Link>
              ))}
            </div>
          </section>

          <p className="flex items-center gap-2 text-[12.5px] text-gray-600">
            <BookOpen className="h-3.5 w-3.5" /> Running it yourself? The install steps are under Quick start in the repository&apos;s README.md.
          </p>
        </div>
      </div>
    </div>
  )
}
