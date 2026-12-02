'use client'

import { useState, useEffect, type ReactNode } from 'react'
import Link from 'next/link'
import { usePathname, useSearchParams } from 'next/navigation'
import {
  BarChart3,
  BookOpen,
  ChevronRight,
  Edit2,
  LayoutDashboard,
  Lightbulb,
  Lock,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Plug,
  Plus,
  Settings,
  Trash2,
  Users,
  X,
  type LucideIcon,
} from 'lucide-react'

import { cn } from '@/lib/utils'
import { apiFetch } from '@/lib/api'
import { useUser } from '@clerk/nextjs'
import WorkspaceSwitcher from '@/components/layout/workspace-switcher'
import { MODULES } from '@/components/layout/nav'
import { SIDEBAR_EVENT, SIDEBAR_KEY, setSidebarCollapsed } from '@/lib/appearance'
import { usePolicy } from '@/lib/policy'

interface ConversationItem {
  id: string
  title: string
  module: string
}

const NEW_CHAT = '/modules/research-assistant'

function GroupLabel({ children, collapsed }: { children: ReactNode; collapsed: boolean }) {
  if (collapsed) return <div className="mx-auto my-3 h-px w-6 bg-[var(--ws-overlay)]/[0.06]" />
  return <div className="mb-1 mt-5 px-2.5 text-[11.5px] font-medium text-gray-500">{children}</div>
}

function NavItem({
  href,
  label,
  icon: Icon,
  active,
  collapsed,
  trailing,
  locked,
}: {
  href: string
  label: string
  icon: LucideIcon
  active: boolean
  collapsed: boolean
  trailing?: ReactNode
  locked?: boolean
}) {
  return (
    <div
      className={cn(
        'group relative flex h-8 items-center rounded-lg transition-colors',
        active ? 'bg-[var(--ws-overlay)]/[0.07] text-[var(--ws-ink)]' : 'text-gray-400 hover:bg-[var(--ws-overlay)]/[0.04] hover:text-gray-100'
      )}
    >
      <Link
        href={href}
        title={locked ? `${label} is turned off in this workspace` : collapsed ? label : undefined}
        aria-current={active ? 'page' : undefined}
        className={cn('flex h-full min-w-0 flex-1 items-center gap-2.5', collapsed ? 'justify-center' : 'px-2.5')}
      >
        <Icon className={cn('h-4 w-4 shrink-0', active ? 'text-[var(--ws-accent-soft)]' : 'text-gray-500 group-hover:text-gray-300')} strokeWidth={1.75} />
        {!collapsed && <span className={cn('truncate text-[13.5px]', locked && 'text-gray-600')}>{label}</span>}
        {!collapsed && locked && <Lock className="ml-auto h-3.5 w-3.5 shrink-0 text-gray-600" aria-label="Turned off" />}
      </Link>
      {!collapsed && trailing}
    </div>
  )
}

export default function Sidebar({ mobileOpen, onClose }: { mobileOpen: boolean; onClose: () => void }) {
  const pathname = usePathname()
  const params = useSearchParams()
  const { isSignedIn } = useUser()
  const { blocked } = usePolicy()

  const [conversations, setConversations] = useState<ConversationItem[]>([])
  const [collapsed, setCollapsed] = useState(false)
  const [expandedModules, setExpandedModules] = useState<Record<string, boolean>>({})
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [menuId, setMenuId] = useState<string | null>(null)

  // The drawer on small screens is never collapsed
  const isCollapsed = collapsed && !mobileOpen

  // Also changed from Settings → Appearance
  useEffect(() => {
    const load = () => setCollapsed(localStorage.getItem(SIDEBAR_KEY) === '1')
    load()
    window.addEventListener(SIDEBAR_EVENT, load)
    return () => window.removeEventListener(SIDEBAR_EVENT, load)
  }, [])
  const toggleCollapsed = () => setSidebarCollapsed(!collapsed)

  // Close the mobile drawer after navigating
  useEffect(() => onClose(), [pathname, params]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as HTMLElement
      if (!target.closest('.conversation-menu-trigger') && !target.closest('.conversation-menu-content')) {
        setMenuId(null)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  useEffect(() => {
    const activeModule = MODULES.find(m => pathname.startsWith(m.href))
    if (activeModule) setExpandedModules(prev => ({ ...prev, [activeModule.id]: true }))
  }, [pathname])

  const fetchConversations = async () => {
    if (!isSignedIn) return
    try {
      const res = await apiFetch('/api/py/conversations')
      if (res.ok) setConversations(await res.json())
    } catch (e) {
      console.error('Failed to fetch conversations:', e)
    }
  }

  useEffect(() => {
    fetchConversations()
    const handleRefresh = () => fetchConversations()
    window.addEventListener('refresh-conversations', handleRefresh)
    return () => window.removeEventListener('refresh-conversations', handleRefresh)
  }, [isSignedIn]) // eslint-disable-line react-hooks/exhaustive-deps

  const deleteConversation = async (id: string) => {
    try {
      // Deletes the conversation and any documents uploaded to it
      const res = await apiFetch(`/api/py/conversations/${id}`, { method: 'DELETE' })
      if (res.ok || res.status === 404) setConversations(cs => cs.filter(c => c.id !== id))
    } catch (e) {
      console.error('Failed to delete conversation:', e)
    }
  }

  const saveEditing = async (id: string) => {
    const title = editTitle.trim()
    setEditingId(null)
    if (!title) return
    try {
      const res = await apiFetch(`/api/py/conversations/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title }),
      })
      if (res.ok) setConversations(cs => cs.map(c => (c.id === id ? { ...c, title } : c)))
    } catch (e) {
      console.error('Failed to rename conversation:', e)
    }
  }

  const settingsTab = pathname.startsWith('/modules/settings') ? params.get('tab') || 'account' : null
  const currentSession = params.get('sessionId')

  return (
    <>
      {/* Backdrop for the mobile drawer */}
      {mobileOpen && <div className="fixed inset-0 z-[125] bg-black/60 md:hidden" onClick={onClose} aria-hidden />}

      <aside
        className={cn(
          'flex shrink-0 flex-col border-r border-[var(--ws-line)]/[0.06] bg-[var(--ws-surface-070708)] transition-[width,transform] duration-200',
          // Desktop: in the flow. Mobile: a drawer below the top bar.
          'fixed inset-y-0 left-0 z-[130] w-[260px] md:relative md:inset-auto md:z-auto md:translate-x-0',
          mobileOpen ? 'translate-x-0' : '-translate-x-full',
          isCollapsed ? 'md:w-[60px]' : 'md:w-[248px]'
        )}
      >
        {mobileOpen && (
          <div className="flex h-12 items-center justify-between border-b border-[var(--ws-line)]/[0.06] px-3 md:hidden">
            <span className="text-[13px] text-gray-400">Menu</span>
            <button onClick={onClose} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-gray-400 hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)]" aria-label="Close menu">
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Workspace switcher: sets X-Workspace-Id for every API call */}
        <WorkspaceSwitcher collapsed={isCollapsed} />

        <div className="mt-2 px-3">
          <a
            href={NEW_CHAT}
            onClick={e => {
              // Already in the assistant: a full load starts a fresh session
              if (pathname !== NEW_CHAT) return
              e.preventDefault()
              window.location.assign(NEW_CHAT)
            }}
            title={isCollapsed ? 'New chat' : undefined}
            className={cn(
              'flex h-8 items-center gap-2 rounded-lg border border-[var(--ws-line)]/[0.1] text-[13px] text-gray-200 transition-colors hover:border-[var(--ws-line)]/25 hover:bg-[var(--ws-overlay)]/[0.05] hover:text-[var(--ws-ink)]',
              isCollapsed ? 'justify-center' : 'px-2.5'
            )}
          >
            <Plus className="h-4 w-4 shrink-0" strokeWidth={2} />
            {!isCollapsed && 'New chat'}
          </a>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 pb-4" aria-label="Sidebar">
          <GroupLabel collapsed={isCollapsed}>Overview</GroupLabel>
          <NavItem href="/modules" label="Dashboard" icon={LayoutDashboard} active={pathname === '/modules'} collapsed={isCollapsed} />

          <GroupLabel collapsed={isCollapsed}>Modules</GroupLabel>
          <div className="space-y-px">
            {MODULES.map(module => {
              const moduleConvs = conversations.filter(c => c.module === module.id)
              const isExpanded = expandedModules[module.id]
              return (
                <div key={module.id}>
                  <NavItem
                    href={module.href}
                    label={module.label}
                    icon={module.icon}
                    active={pathname.startsWith(module.href)}
                    locked={blocked.includes(module.id)}
                    collapsed={isCollapsed}
                    trailing={
                      moduleConvs.length > 0 && (
                        <button
                          onClick={() => setExpandedModules(prev => ({ ...prev, [module.id]: !prev[module.id] }))}
                          className="mr-1 flex h-6 w-6 items-center justify-center rounded-md text-gray-500 hover:bg-[var(--ws-overlay)]/[0.08] hover:text-[var(--ws-ink)]"
                          aria-label={`${isExpanded ? 'Hide' : 'Show'} ${module.label} history`}
                          aria-expanded={!!isExpanded}
                        >
                          <ChevronRight className={cn('h-3.5 w-3.5 transition-transform', isExpanded && 'rotate-90')} />
                        </button>
                      )
                    }
                  />

                  {!isCollapsed && isExpanded && moduleConvs.length > 0 && (
                    <div className="mb-1.5 ml-[17px] mt-px space-y-px border-l border-[var(--ws-line)]/[0.06] pl-2">
                      {moduleConvs.map(conv => {
                        const isCurrent = pathname.startsWith(module.href) && currentSession === conv.id
                        return (
                          <div key={conv.id} className="group/item relative">
                            {editingId === conv.id ? (
                              <input
                                autoFocus
                                value={editTitle}
                                onChange={e => setEditTitle(e.target.value)}
                                onKeyDown={e => {
                                  if (e.key === 'Enter') saveEditing(conv.id)
                                  else if (e.key === 'Escape') setEditingId(null)
                                }}
                                onBlur={() => saveEditing(conv.id)}
                                aria-label="Conversation title"
                                className="h-7 w-full rounded-md border border-[var(--ws-accent)]/50 bg-transparent px-2 text-[12.5px] text-[var(--ws-ink)] outline-none"
                              />
                            ) : (
                              <Link
                                href={`/modules/${conv.module}?sessionId=${encodeURIComponent(conv.id)}`}
                                className={cn(
                                  'flex h-7 items-center rounded-md px-2 transition-colors',
                                  isCurrent ? 'bg-[var(--ws-overlay)]/[0.06] text-[var(--ws-ink)]' : 'text-gray-500 hover:bg-[var(--ws-overlay)]/[0.03] hover:text-gray-200'
                                )}
                              >
                                <span className="block truncate text-[12.5px] group-hover/item:pr-6">{conv.title}</span>
                              </Link>
                            )}

                            {editingId !== conv.id && (
                              <button
                                onClick={() => setMenuId(menuId === conv.id ? null : conv.id)}
                                className="conversation-menu-trigger absolute right-1 top-1/2 -translate-y-1/2 rounded-md p-1 text-gray-500 opacity-0 transition-opacity hover:bg-[var(--ws-overlay)]/[0.08] hover:text-[var(--ws-ink)] focus:opacity-100 group-hover/item:opacity-100"
                                aria-label={`Options for ${conv.title}`}
                              >
                                <MoreHorizontal className="h-3.5 w-3.5" />
                              </button>
                            )}

                            {menuId === conv.id && (
                              <div className="conversation-menu-content absolute right-0 top-8 z-[100] w-36 overflow-hidden rounded-xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)]/95 p-1 shadow-[0_20px_50px_-12px_rgba(0,0,0,0.8)] backdrop-blur-xl">
                                <button
                                  onClick={() => {
                                    setEditingId(conv.id)
                                    setEditTitle(conv.title)
                                    setMenuId(null)
                                  }}
                                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-[13px] text-gray-300 hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)]"
                                >
                                  <Edit2 className="h-3.5 w-3.5" /> Rename
                                </button>
                                <div className="mx-1 my-1 h-px bg-[var(--ws-overlay)]/[0.06]" />
                                <button
                                  onClick={() => {
                                    deleteConversation(conv.id)
                                    setMenuId(null)
                                  }}
                                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-[13px] text-red-300/90 hover:bg-red-500/10"
                                >
                                  <Trash2 className="h-3.5 w-3.5" /> Delete
                                </button>
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              )
            })}
            <NavItem href="/modules/prompts" label="Prompt library" icon={Lightbulb} active={pathname.startsWith('/modules/prompts')} collapsed={isCollapsed} locked={blocked.includes('prompts')} />
          </div>

          <GroupLabel collapsed={isCollapsed}>Workspace</GroupLabel>
          <div className="space-y-px">
            <NavItem href="/modules/settings?tab=members" label="Members" icon={Users} active={settingsTab === 'members'} collapsed={isCollapsed} />
            <NavItem href="/modules/settings?tab=usage" label="Usage" icon={BarChart3} active={settingsTab === 'usage'} collapsed={isCollapsed} />
            <NavItem href="/modules/settings?tab=integrations" label="Integrations" icon={Plug} active={settingsTab === 'integrations'} collapsed={isCollapsed} />
            <NavItem
              href="/modules/settings?tab=account"
              label="Settings"
              icon={Settings}
              active={!!settingsTab && !['members', 'usage', 'integrations'].includes(settingsTab)}
              collapsed={isCollapsed}
            />
            <NavItem href="/modules/docs" label="Docs" icon={BookOpen} active={pathname.startsWith('/modules/docs')} collapsed={isCollapsed} />
          </div>
        </nav>

        <div className="hidden shrink-0 border-t border-[var(--ws-line)]/[0.06] p-2 md:block">
          <button
            onClick={toggleCollapsed}
            className={cn(
              'flex h-8 w-full items-center gap-2.5 rounded-lg text-[12.5px] text-gray-500 transition-colors hover:bg-[var(--ws-overlay)]/[0.04] hover:text-gray-200',
              isCollapsed ? 'justify-center' : 'px-2.5'
            )}
            aria-label={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {isCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            {!isCollapsed && 'Collapse'}
          </button>
        </div>
      </aside>
    </>
  )
}
