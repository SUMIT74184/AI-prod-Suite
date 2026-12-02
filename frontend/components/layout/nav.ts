import {
  BarChart3,
  Bell,
  CreditCard,
  Palette,
  Plug,
  ShieldCheck,
  BookOpen,
  Brain,
  Code2,
  GitPullRequest,
  LayoutDashboard,
  Lightbulb,
  Search,
  Settings,
  Users,
  Workflow,
  type LucideIcon,
} from 'lucide-react'

export interface NavModule {
  id: string
  href: string
  label: string
  blurb: string
  icon: LucideIcon
}

/** The AI modules: top-bar "Modules" menu, sidebar, and search. */
export const MODULES: NavModule[] = [
  { id: 'research-assistant', href: '/modules/research-assistant', label: 'Research Assistant', blurb: 'Chat with your PDFs, docs, videos and pages', icon: Brain },
  { id: 'code-reviewer', href: '/modules/code-reviewer', label: 'Code Reviewer', blurb: 'Find bugs, security and performance issues', icon: Code2 },
  { id: 'web-research-agent', href: '/modules/web-research-agent', label: 'Web Research', blurb: 'Search the web and get a sourced report', icon: Search },
  { id: 'workflow-automation', href: '/modules/workflow-automation', label: 'Workflows', blurb: 'Chain AI steps into pipelines', icon: Workflow },
]

/** Right side of the top bar. `match` decides when the link shows as current. */
export const TOP_LINKS: { href: string; label: string; match: (path: string) => boolean }[] = [
  { href: '/modules', label: 'Dashboard', match: p => p === '/modules' },
  { href: '/modules/prompts', label: 'Prompts', match: p => p.startsWith('/modules/prompts') },
  { href: '/modules/docs', label: 'Docs', match: p => p.startsWith('/modules/docs') || p.endsWith('/docs') },
]

/** Everything the top-bar search can jump to besides chats. */
export const SEARCH_PAGES: { href: string; label: string; hint: string; icon: LucideIcon }[] = [
  { href: '/modules', label: 'Dashboard', hint: 'Recent work and runs', icon: LayoutDashboard },
  ...MODULES.map(m => ({ href: m.href, label: m.label, hint: m.blurb, icon: m.icon })),
  { href: '/modules/prompts', label: 'Prompt library', hint: 'Versioned prompts', icon: Lightbulb },
  { href: '/modules/code-reviewer/github', label: 'PR reviews', hint: 'Code Reviewer · GitHub', icon: GitPullRequest },
  { href: '/modules/code-reviewer/integrations', label: 'Git integrations', hint: 'Code Reviewer · repositories', icon: Code2 },
  { href: '/modules/docs', label: 'Docs', hint: 'Guides for every module', icon: BookOpen },
  { href: '/modules/code-reviewer/docs', label: 'Code Reviewer docs', hint: 'Docs', icon: BookOpen },
  { href: '/modules/settings?tab=account', label: 'Account', hint: 'Settings', icon: Settings },
  { href: '/modules/settings?tab=members', label: 'Members', hint: 'Settings · workspace', icon: Users },
  { href: '/modules/settings?tab=appearance', label: 'Appearance', hint: 'Settings · size, motion', icon: Palette },
  { href: '/modules/settings?tab=usage', label: 'Usage', hint: 'Settings · workspace activity', icon: BarChart3 },
  { href: '/modules/settings?tab=billing', label: 'Billing', hint: 'Settings · plan, AI costs, limits', icon: CreditCard },
  { href: '/modules/settings?tab=parental', label: 'Parental controls', hint: 'Settings · modules, sites, limits', icon: ShieldCheck },
  { href: '/modules/settings?tab=notifications', label: 'Notifications', hint: 'Settings · Slack, Discord, Teams', icon: Bell },
  { href: '/modules/settings?tab=integrations', label: 'Integrations', hint: 'Settings · GitHub, Slack, webhooks', icon: Plug },
]
