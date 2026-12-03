import {
  ArrowRightLeft, BarChart3, Brain, Clock, Cog, Database, Download, FileCheck, GitBranch, Globe, Library, Mail,
  MessageSquare, MousePointerClick, Search, Sparkles, Upload, Webhook, type LucideIcon,
} from 'lucide-react'

// Icon names come from the backend block catalog (registry.py `icon`)
const ICONS: Record<string, LucideIcon> = {
  'arrow-right-left': ArrowRightLeft, 'bar-chart-3': BarChart3, brain: Brain, clock: Clock, cog: Cog,
  database: Database, download: Download, 'file-check': FileCheck, 'git-branch': GitBranch, globe: Globe, library: Library,
  mail: Mail, 'message-square': MessageSquare, 'mouse-pointer-click': MousePointerClick, search: Search,
  sparkles: Sparkles, upload: Upload, webhook: Webhook,
}

export default function BlockIcon({ name, className }: { name: string; className?: string }) {
  const Icon = ICONS[name] ?? Cog
  return <Icon className={className} />
}
