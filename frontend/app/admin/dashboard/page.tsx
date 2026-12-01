'use client'

import { useCallback, useEffect, useState } from 'react'
import Link from 'next/link'
import { UserButton, useUser } from '@clerk/nextjs'
import { Activity, Users, Database, ShieldAlert, Search, ArrowLeft, Loader2, CheckCircle2, XCircle } from 'lucide-react'
import { apiError, apiFetch } from '@/lib/api'

// Shapes returned by backend/app/routers/admin.py
interface Overview {
  users: { total: number; active_7d: number; new_7d: number }
  workspaces: number
  conversations_30d: number
  actions_24h: number
  actions_30d_by_type: { action: string; count: number }[]
  prompt_runs_30d: { runs: number; tokens: number; cost_usd: number; avg_latency_ms: number | null }
}

interface AdminUser {
  id: string
  email: string | null
  name: string | null
  email_verified: boolean
  is_admin: boolean
  created_at: string
  last_seen_at: string | null
  workspaces: number
  actions_30d: number
}

interface AuditEvent {
  id: number
  action: string
  email: string | null
  user_id: string | null
  resource_type: string | null
  resource_id: string | null
  details: Record<string, unknown>
  created_at: string
}

interface LlmInfo {
  provider: string
  openrouter_model: string | null
  openrouter_configured: boolean
  gemini_configured: boolean
}

type Tab = 'overview' | 'users' | 'activity' | 'models'

const TABS: { id: Tab; label: string; icon: typeof Activity }[] = [
  { id: 'overview', label: 'Overview', icon: Activity },
  { id: 'users', label: 'Users', icon: Users },
  { id: 'activity', label: 'Activity', icon: ShieldAlert },
  { id: 'models', label: 'Models & API', icon: Database },
]

function formatDate(iso: string | null) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

async function getJson<T>(path: string): Promise<T> {
  const res = await apiFetch(path)
  if (!res.ok) throw Object.assign(new Error(await apiError(res)), { status: res.status })
  return res.json()
}

export default function AdminDashboard() {
  const { user } = useUser()
  const [access, setAccess] = useState<'checking' | 'allowed' | 'denied'>('checking')
  const [activeTab, setActiveTab] = useState<Tab>('overview')
  const [error, setError] = useState('')

  const [overview, setOverview] = useState<Overview | null>(null)
  const [users, setUsers] = useState<{ total: number; items: AdminUser[] } | null>(null)
  const [query, setQuery] = useState('')
  const [activity, setActivity] = useState<AuditEvent[] | null>(null)
  const [llm, setLlm] = useState<LlmInfo | null>(null)

  // The backend decides who is an admin (verified email in ADMIN_EMAILS)
  useEffect(() => {
    getJson<{ is_admin: boolean }>('/api/py/me')
      .then(me => setAccess(me.is_admin ? 'allowed' : 'denied'))
      .catch(e => { setError(e.message); setAccess('denied') })
  }, [])

  const load = useCallback(async (tab: Tab, q = '') => {
    setError('')
    try {
      if (tab === 'overview') setOverview(await getJson<Overview>('/api/py/admin/overview'))
      if (tab === 'users') setUsers(await getJson(`/api/py/admin/users?limit=100${q ? `&q=${encodeURIComponent(q)}` : ''}`))
      if (tab === 'activity') setActivity(await getJson<AuditEvent[]>('/api/py/admin/activity?limit=100'))
      if (tab === 'models') setLlm(await getJson<LlmInfo>('/api/py/health/llm'))
    } catch (e) {
      setError((e as Error).message)
    }
  }, [])

  useEffect(() => {
    if (access === 'allowed') load(activeTab)
  }, [access, activeTab, load])

  // Search users as the admin types, without a request per keystroke
  useEffect(() => {
    if (access !== 'allowed' || activeTab !== 'users') return
    const t = setTimeout(() => load('users', query.trim()), 300)
    return () => clearTimeout(t)
  }, [query, access, activeTab, load])

  if (access === 'checking') {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0a0a0a] text-gray-400">
        <Loader2 className="h-5 w-5 animate-spin" />
      </div>
    )
  }

  if (access === 'denied') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-[#0a0a0a] px-4 text-center text-white">
        <ShieldAlert className="h-8 w-8 text-red-500" />
        <h1 className="text-xl font-medium">Admins only</h1>
        <p className="max-w-sm text-sm text-gray-400">
          {error || 'Your account does not have admin access. Admins are set on the server with ADMIN_EMAILS.'}
        </p>
        <Link href="/modules/research-assistant" className="text-sm text-gray-300 underline underline-offset-4 hover:text-white">
          Back to the app
        </Link>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-[#0a0a0a] text-white flex font-sans selection:bg-red-500/30">
      <div className="fixed inset-0 pointer-events-none">
        <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[1000px] h-[800px] opacity-[0.03] bg-[radial-gradient(ellipse_at_center,#ef4444_0%,transparent_70%)]" />
      </div>

      <aside className="w-64 border-r border-red-500/10 bg-black/50 backdrop-blur-md flex flex-col relative z-10">
        <div className="h-16 flex items-center px-6 border-b border-red-500/10">
          <div className="flex items-center gap-3">
            <ShieldAlert className="w-5 h-5 text-red-500" />
            <span className="font-semibold tracking-wide">Admin Portal</span>
          </div>
        </div>
        <nav className="flex-1 py-6 px-4 space-y-2">
          {TABS.map(t => (
            <button
              key={t.id}
              onClick={() => setActiveTab(t.id)}
              className={`w-full flex items-center gap-3 px-4 py-2.5 rounded-lg text-sm font-medium transition-all ${activeTab === t.id ? 'bg-red-500/10 text-red-400 border border-red-500/20' : 'text-gray-400 hover:text-white hover:bg-white/5'}`}
            >
              <t.icon className="w-4 h-4" /> {t.label}
            </button>
          ))}
        </nav>
        <div className="p-4 border-t border-red-500/10">
          <Link href="/modules/research-assistant" className="w-full flex items-center gap-3 px-4 py-2.5 rounded-lg text-sm font-medium text-gray-400 hover:text-white hover:bg-white/5 transition-all">
            <ArrowLeft className="w-4 h-4" /> Back to app
          </Link>
        </div>
      </aside>

      <main className="flex-1 flex flex-col min-w-0 relative z-10 h-screen overflow-y-auto">
        <header className="h-16 flex items-center justify-between px-8 border-b border-white/5 bg-black/20 backdrop-blur-sm sticky top-0 z-20">
          <h1 className="text-lg font-medium">{TABS.find(t => t.id === activeTab)?.label}</h1>
          <div className="flex items-center gap-4">
            <span className="text-sm font-mono text-gray-500">{user?.primaryEmailAddress?.emailAddress}</span>
            <UserButton />
          </div>
        </header>

        <div className="p-8 max-w-6xl mx-auto w-full">
          {error && (
            <div className="mb-6 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">{error}</div>
          )}

          {activeTab === 'overview' && (
            !overview ? <Loading /> : (
              <div className="space-y-6">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                  <Metric label="Users" value={overview.users.total} note={`${overview.users.new_7d} new this week`} />
                  <Metric label="Active users (7 days)" value={overview.users.active_7d} note={`${overview.workspaces} workspaces`} />
                  <Metric label="Actions (24 h)" value={overview.actions_24h} note={`${overview.conversations_30d} conversations in 30 days`} />
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  <div className="bg-white/5 border border-white/10 rounded-2xl p-6">
                    <h3 className="text-lg font-medium mb-4">Most common actions (30 days)</h3>
                    {overview.actions_30d_by_type.length === 0 ? (
                      <p className="text-sm text-gray-500">No activity yet.</p>
                    ) : (
                      <ul className="space-y-2 text-sm">
                        {overview.actions_30d_by_type.map(a => (
                          <li key={a.action} className="flex items-center justify-between rounded-lg bg-black/40 px-4 py-2.5">
                            <span className="font-mono text-gray-300">{a.action}</span>
                            <span className="tabular-nums text-gray-400">{a.count.toLocaleString()}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div className="bg-white/5 border border-white/10 rounded-2xl p-6">
                    <h3 className="text-lg font-medium mb-1">Prompt library runs (30 days)</h3>
                    <p className="mb-4 text-xs text-gray-500">Tokens and cost are only recorded for prompt library runs so far.</p>
                    <dl className="grid grid-cols-2 gap-4 text-sm">
                      <Stat label="Runs" value={overview.prompt_runs_30d.runs.toLocaleString()} />
                      <Stat label="Tokens" value={overview.prompt_runs_30d.tokens.toLocaleString()} />
                      <Stat label="Estimated cost" value={`$${overview.prompt_runs_30d.cost_usd.toFixed(2)}`} />
                      <Stat label="Average latency" value={overview.prompt_runs_30d.avg_latency_ms == null ? '—' : `${Math.round(overview.prompt_runs_30d.avg_latency_ms)} ms`} />
                    </dl>
                  </div>
                </div>
              </div>
            )
          )}

          {activeTab === 'users' && (
            <div className="space-y-6">
              <div className="flex items-center justify-between">
                <div className="relative">
                  <Search className="w-4 h-4 text-gray-500 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={query}
                    onChange={e => setQuery(e.target.value)}
                    placeholder="Search by email or name"
                    className="bg-white/5 border border-white/10 rounded-lg pl-9 pr-4 py-2 text-sm focus:outline-none focus:border-white/20 w-72"
                  />
                </div>
                {users && <span className="text-sm text-gray-500">{users.total.toLocaleString()} users</span>}
              </div>
              {!users ? <Loading /> : (
                <div className="bg-white/5 border border-white/10 rounded-2xl overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="bg-black/40 border-b border-white/10 text-gray-400 uppercase tracking-wider font-mono text-xs">
                      <tr>
                        <th className="px-6 py-4 font-medium">User</th>
                        <th className="px-6 py-4 font-medium">Role</th>
                        <th className="px-6 py-4 font-medium">Email</th>
                        <th className="px-6 py-4 font-medium text-right">Actions (30 d)</th>
                        <th className="px-6 py-4 font-medium">Last seen</th>
                        <th className="px-6 py-4 font-medium">Joined</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/5">
                      {users.items.map(u => (
                        <tr key={u.id} className="hover:bg-white/5 transition-colors">
                          <td className="px-6 py-4">
                            <div className="font-medium text-white">{u.name || '—'}</div>
                            <div className="text-gray-500">{u.email || u.id}</div>
                          </td>
                          <td className="px-6 py-4">
                            <span className={`px-2.5 py-1 rounded-md text-xs font-mono uppercase ${u.is_admin ? 'bg-red-500/20 text-red-400' : 'bg-white/10 text-gray-300'}`}>
                              {u.is_admin ? 'admin' : 'user'}
                            </span>
                          </td>
                          <td className="px-6 py-4">
                            <div className="flex items-center gap-2 text-gray-300">
                              {u.email_verified
                                ? <><CheckCircle2 className="w-4 h-4 text-emerald-500" /> Verified</>
                                : <><XCircle className="w-4 h-4 text-gray-500" /> Not verified</>}
                            </div>
                          </td>
                          <td className="px-6 py-4 text-right tabular-nums text-gray-300">{u.actions_30d.toLocaleString()}</td>
                          <td className="px-6 py-4 text-gray-400">{formatDate(u.last_seen_at)}</td>
                          <td className="px-6 py-4 text-gray-400">{formatDate(u.created_at)}</td>
                        </tr>
                      ))}
                      {users.items.length === 0 && (
                        <tr><td colSpan={6} className="px-6 py-10 text-center text-gray-500">No users match.</td></tr>
                      )}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {activeTab === 'activity' && (
            !activity ? <Loading /> : (
              <div className="bg-white/5 border border-white/10 rounded-2xl overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-black/40 border-b border-white/10 text-gray-400 uppercase tracking-wider font-mono text-xs">
                    <tr>
                      <th className="px-6 py-4 font-medium">Time</th>
                      <th className="px-6 py-4 font-medium">User</th>
                      <th className="px-6 py-4 font-medium">Action</th>
                      <th className="px-6 py-4 font-medium">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/5">
                    {activity.map(e => (
                      <tr key={e.id} className="hover:bg-white/5 align-top">
                        <td className="px-6 py-3 whitespace-nowrap text-gray-400">{formatDate(e.created_at)}</td>
                        <td className="px-6 py-3 text-gray-300">{e.email || e.user_id || 'system'}</td>
                        <td className="px-6 py-3 font-mono text-gray-200">{e.action}</td>
                        <td className="px-6 py-3 font-mono text-xs text-gray-500 break-all">
                          {Object.keys(e.details || {}).length ? JSON.stringify(e.details) : (e.resource_id || '')}
                        </td>
                      </tr>
                    ))}
                    {activity.length === 0 && (
                      <tr><td colSpan={4} className="px-6 py-10 text-center text-gray-500">No activity yet.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            )
          )}

          {activeTab === 'models' && (
            !llm ? <Loading /> : (
              <div className="bg-white/5 border border-white/10 rounded-2xl p-6 space-y-4">
                <div>
                  <h3 className="text-lg font-medium mb-1">Active LLM provider</h3>
                  <p className="text-sm text-gray-400">Set on the server with OPENROUTER_API_KEY, OPENROUTER_MODEL and GEMINI_API_KEY.</p>
                </div>
                <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
                  <Stat label="Provider in use" value={llm.provider} />
                  <Stat label="OpenRouter model" value={llm.openrouter_model || '—'} />
                  <Stat label="OpenRouter key" value={llm.openrouter_configured ? 'Configured' : 'Not set'} />
                  <Stat label="Gemini key" value={llm.gemini_configured ? 'Configured' : 'Not set'} />
                </dl>
              </div>
            )
          )}
        </div>
      </main>
    </div>
  )
}

function Loading() {
  return <div className="flex justify-center py-16 text-gray-500"><Loader2 className="h-5 w-5 animate-spin" /></div>
}

function Metric({ label, value, note }: { label: string; value: number; note: string }) {
  return (
    <div className="bg-white/5 border border-white/10 rounded-2xl p-6">
      <p className="text-gray-400 text-sm font-medium mb-2">{label}</p>
      <h3 className="text-4xl font-semibold tabular-nums">{value.toLocaleString()}</h3>
      <p className="mt-2 text-xs text-gray-500">{note}</p>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-black/40 px-4 py-3">
      <dt className="text-xs text-gray-500">{label}</dt>
      <dd className="mt-1 text-gray-200 break-all">{value}</dd>
    </div>
  )
}
