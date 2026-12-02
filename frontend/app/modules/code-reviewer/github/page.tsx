'use client'

export const dynamic = 'force-dynamic'

import { Suspense, useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { ArrowLeft, ExternalLink, GitPullRequest, Loader2, RefreshCw, Unlink } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ModuleHeader, MonoLabel, StatusDot, ui } from '@/components/workspace/kit'
import { apiError, apiFetch } from '@/lib/api'
import GitHubAppSetup, { CommandLine, smeeCommand } from '@/components/github/app-setup'

// Shapes returned by backend/app/routers/github.py
interface Installation {
  id: number
  account: string
  account_type: string | null
  suspended: boolean
  linked_at: string
  settings_url: string
}

interface PrReview {
  id: string
  repo: string
  pr_number: number
  pr_title: string | null
  pr_url: string | null
  head_sha: string
  status: 'queued' | 'running' | 'completed' | 'failed' | 'superseded' | 'cancelled' | 'skipped'
  health_score: number | null
  findings: number
  inline_comments: number
  github_review_url: string | null
  error: string | null
  created_at: string
}

interface Status {
  configured: boolean
  app_slug: string | null
  can_setup: boolean
  app_source: 'env' | 'app' | null
  app: { app_id: string; slug: string; owner: string | null; html_url: string | null; webhook_url: string | null } | null
  encryption_ready: boolean
  installations: Installation[]
  reviews: PrReview[]
}

// lucide-react 1.x has no brand logos, so the GitHub mark is drawn here
function GithubMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden className={className}>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z" />
    </svg>
  )
}

const STATUS_LABEL: Record<PrReview['status'], string> = {
  queued: 'Queued',
  running: 'Reviewing',
  completed: 'Posted',
  failed: 'Failed',
  superseded: 'Replaced by newer push',
  cancelled: 'PR closed',
  skipped: 'Skipped',
}

function tone(s: PrReview['status']): 'idle' | 'live' | 'done' | 'error' {
  if (s === 'queued' || s === 'running') return 'live'
  if (s === 'completed') return 'done'
  if (s === 'failed') return 'error'
  return 'idle'
}

function timeAgo(iso: string) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return new Date(iso).toLocaleDateString()
}

function GitHubReviewsContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const [status, setStatus] = useState<Status | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const linking = useRef(false)

  const load = useCallback(async () => {
    const res = await apiFetch('/api/py/github/status')
    if (!res.ok) {
      setError(await apiError(res, 'Could not load GitHub status.'))
      return
    }
    setStatus(await res.json())
  }, [])

  // GitHub sends the user back here with ?code= (and ?state= on the authorize-only path)
  useEffect(() => {
    const code = searchParams.get('code')
    if (!code || linking.current) return
    linking.current = true
    const state = searchParams.get('state')
    ;(async () => {
      setBusy('link')
      const res = await apiFetch('/api/py/github/link', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(state ? { code, state } : { code }),
      })
      if (res.ok) {
        const r = await res.json()
        const parts = []
        if (r.linked.length) parts.push(`Connected ${r.linked.join(', ')}.`)
        if (r.already_linked_elsewhere.length) parts.push(`${r.already_linked_elsewhere.join(', ')} is already connected to another workspace.`)
        if (!r.found) parts.push('No installations of the app were found on your GitHub account. Install it first.')
        setNotice(parts.join(' ') || 'Nothing new to connect.')
      } else {
        setError(await apiError(res, 'Could not connect GitHub.'))
      }
      setBusy(null)
      // Drop the one-time code from the address bar
      router.replace('/modules/code-reviewer/github')
      load()
    })()
  }, [searchParams, router, load])

  useEffect(() => {
    if (!searchParams.get('code')) load()
  }, [load, searchParams])

  // Refresh while any review is in progress
  const active = status?.reviews.some(r => r.status === 'queued' || r.status === 'running')
  useEffect(() => {
    if (!active) return
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [active, load])

  const connect = async (mode: 'install' | 'authorize') => {
    setError('')
    setBusy(mode)
    const res = await apiFetch('/api/py/github/connect', { method: 'POST' })
    if (!res.ok) {
      setError(await apiError(res, 'Could not start connecting GitHub.'))
      setBusy(null)
      return
    }
    const urls = await res.json()
    window.location.href = mode === 'install' ? urls.install_url : urls.authorize_url
  }

  const unlink = async (inst: Installation) => {
    setError('')
    setBusy(`unlink-${inst.id}`)
    const res = await apiFetch(`/api/py/github/installations/${inst.id}`, { method: 'DELETE' })
    if (res.ok) setNotice(`Disconnected ${inst.account}. Uninstall the app on GitHub too to stop all events.`)
    else setError(await apiError(res, 'Could not disconnect.'))
    setBusy(null)
    load()
  }

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[#0a0a0a]">
      <ModuleHeader
        index="M.02"
        section="Engineering · Pull requests"
        title="Pull request"
        accent="reviews"
        description="Every pull request gets reviewed automatically, with comments on the lines that matter"
        leading={
          <Link href="/modules/code-reviewer" className={cn(ui.iconBtn, 'border border-white/[0.08]')} aria-label="Back to Code Reviewer">
            <ArrowLeft className="h-4 w-4" />
          </Link>
        }
        actions={
          status && (
            <button onClick={load} className={ui.btnOutline} aria-label="Refresh">
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
          )
        }
      />

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-5xl space-y-6 px-4 py-8 sm:px-6">
          {error && <div className="rounded-xl border border-red-400/30 bg-red-500/10 px-4 py-3 text-[13.5px] text-red-300">{error}</div>}
          {notice && <div className="rounded-xl border border-emerald-400/20 bg-emerald-500/10 px-4 py-3 text-[13.5px] text-emerald-200">{notice}</div>}

          {!status ? (
            <div className="flex justify-center py-20 text-gray-500"><Loader2 className="h-5 w-5 animate-spin" /></div>
          ) : !status.configured ? (
            <GitHubAppSetup canSetup={status.can_setup} encryptionReady={status.encryption_ready} />
          ) : (
            <>
              {/* Connected accounts */}
              <section className={cn(ui.card, 'p-6')}>
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div>
                    <MonoLabel index="01">Connected accounts</MonoLabel>
                    <p className="mt-2 max-w-xl text-[13.5px] text-gray-400">
                      Reviews run when a pull request is opened or marked ready, and again on every push.
                      Drafts are skipped, and pull requests from forks are only reviewed for members and collaborators.
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button onClick={() => connect('install')} disabled={!!busy} className={ui.btnPrimary}>
                      {busy === 'install' || busy === 'link' ? <Loader2 className="h-4 w-4 animate-spin" /> : <GithubMark className="h-4 w-4" />}
                      Install on GitHub
                    </button>
                    <button onClick={() => connect('authorize')} disabled={!!busy} className={ui.btnOutline} title="Use this if the app is already installed on your account or organization">
                      {busy === 'authorize' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                      Already installed? Link it
                    </button>
                  </div>
                </div>

                {status.installations.length > 0 ? (
                  <ul className="mt-5 divide-y divide-white/[0.06] rounded-xl border border-white/[0.06]">
                    {status.installations.map(inst => (
                      <li key={inst.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                        <div className="flex items-center gap-3">
                          <GithubMark className="h-4 w-4 text-gray-400" />
                          <span className="text-[14px] text-white">{inst.account}</span>
                          <span className={ui.chip}>{inst.account_type === 'Organization' ? 'Organization' : 'Personal'}</span>
                          {inst.suspended && <span className={cn(ui.chip, 'text-amber-300')}>Suspended</span>}
                        </div>
                        <div className="flex items-center gap-2">
                          <a href={inst.settings_url} target="_blank" rel="noreferrer" className={ui.btnOutline}>
                            Choose repositories <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                          <button onClick={() => unlink(inst)} disabled={!!busy} className={ui.btnDanger}>
                            {busy === `unlink-${inst.id}` ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Unlink className="h-3.5 w-3.5" />}
                            Disconnect
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-5 rounded-xl border border-dashed border-white/[0.1] px-4 py-6 text-center text-[13.5px] text-gray-500">
                    No GitHub accounts connected to this workspace yet.
                  </p>
                )}
              </section>

              {/* The app itself, for admins who created it from here */}
              {status.app && (
                <section className={cn(ui.card, 'p-6')}>
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <MonoLabel index="00">GitHub App</MonoLabel>
                      <p className="mt-2 text-[13.5px] text-gray-400">
                        <span className="font-mono text-gray-200">{status.app.slug}</span>
                        {status.app.owner && <> · owned by {status.app.owner}</>} · created from this app
                      </p>
                    </div>
                    {status.app.html_url && (
                      <a href={status.app.html_url} target="_blank" rel="noreferrer" className={ui.btnOutline}>
                        App on GitHub <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    )}
                  </div>
                  {status.app.webhook_url?.startsWith('https://smee.io/') && (
                    <div className="mt-4">
                      <p className="mb-2 text-[12.5px] text-gray-500">
                        Webhooks go through smee.io. While testing locally, keep this running so pull request events reach the backend:
                      </p>
                      <CommandLine command={smeeCommand(status.app.webhook_url)} />
                    </div>
                  )}
                </section>
              )}

              {/* Recent reviews */}
              <section className={cn(ui.card, 'p-6')}>
                <MonoLabel index="02">Recent pull request reviews</MonoLabel>
                {status.reviews.length === 0 ? (
                  <p className="mt-5 text-[13.5px] text-gray-500">
                    No reviews yet. Open a pull request in a connected repository and it will appear here.
                  </p>
                ) : (
                  <ul className="mt-5 space-y-2">
                    {status.reviews.map(r => (
                      <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.06] bg-black/30 px-4 py-3">
                        <div className="flex min-w-0 items-center gap-3">
                          <GitPullRequest className="h-4 w-4 shrink-0 text-[#ffc285]" />
                          <div className="min-w-0">
                            <a href={r.pr_url || '#'} target="_blank" rel="noreferrer" className="block truncate text-[14px] text-white hover:underline">
                              {r.pr_title || `Pull request #${r.pr_number}`}
                            </a>
                            <p className="truncate font-mono text-[11px] text-gray-500">
                              {r.repo}#{r.pr_number} · {r.head_sha.slice(0, 7)} · {timeAgo(r.created_at)}
                            </p>
                            {r.error && <p className="mt-0.5 text-[12px] text-gray-500">{r.error}</p>}
                          </div>
                        </div>
                        <div className="flex items-center gap-4">
                          {r.status === 'completed' && (
                            <span className="text-[13px] text-gray-300">
                              <span className="tabular-nums text-white">{r.health_score}</span>/100 · {r.findings} finding{r.findings === 1 ? '' : 's'}
                            </span>
                          )}
                          <span className="flex items-center gap-2 text-[12.5px] text-gray-400">
                            <StatusDot tone={tone(r.status)} /> {STATUS_LABEL[r.status]}
                          </span>
                          {r.github_review_url && (
                            <a href={r.github_review_url} target="_blank" rel="noreferrer" className={ui.iconBtn} aria-label="Open the review on GitHub">
                              <ExternalLink className="h-4 w-4" />
                            </a>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export default function GitHubReviewsPage() {
  return (
    <Suspense fallback={<div className="flex h-full items-center justify-center text-gray-500"><Loader2 className="h-5 w-5 animate-spin" /></div>}>
      <GitHubReviewsContent />
    </Suspense>
  )
}
