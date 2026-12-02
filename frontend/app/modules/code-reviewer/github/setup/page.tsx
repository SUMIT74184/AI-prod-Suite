'use client'

export const dynamic = 'force-dynamic'

import { Suspense, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { ArrowLeft, CheckCircle2, ExternalLink, Loader2, XCircle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ModuleHeader, ui } from '@/components/workspace/kit'
import { CommandLine, smeeCommand } from '@/components/github/app-setup'
import { apiError, apiFetch } from '@/lib/api'

interface AppInfo {
  app_id: string
  slug: string
  owner: string | null
  html_url: string | null
  webhook_url: string | null
}

// GitHub redirects here after "Create GitHub App" with ?code=&state=
function SetupCallback() {
  const params = useSearchParams()
  const router = useRouter()
  const started = useRef(false)
  const [app, setApp] = useState<AppInfo | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (started.current) return
    started.current = true
    if (params.get('done')) {
      // Reloaded after the one-time code was used
      router.replace('/modules/code-reviewer/github')
      return
    }
    const code = params.get('code')
    const state = params.get('state')
    if (!code || !state) {
      setError('GitHub didn’t send back a setup code. Start the setup again.')
      return
    }
    ;(async () => {
      const res = await apiFetch('/api/py/github/setup/complete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code, state }),
      })
      if (res.ok) setApp(await res.json())
      else setError(await apiError(res, 'Could not finish setting up the GitHub App.'))
      // The code is single-use; keep it out of the address bar and history
      router.replace('/modules/code-reviewer/github/setup?done=1')
    })()
  }, [params, router])

  const smee = app?.webhook_url?.startsWith('https://smee.io/')

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--ws-surface-0a0a0a)]">
      <ModuleHeader
        index="M.02"
        section="Engineering · Pull requests"
        title="GitHub App"
        accent="setup"
        leading={
          <Link href="/modules/code-reviewer/github" className={cn(ui.iconBtn, 'border border-[var(--ws-line)]/[0.08]')} aria-label="Back to PR reviews">
            <ArrowLeft className="h-4 w-4" />
          </Link>
        }
      />
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl px-6 py-10">
          {!app && !error && (
            <div className="flex items-center gap-3 text-[14px] text-gray-400">
              <Loader2 className="h-4 w-4 animate-spin" /> Finishing setup with GitHub…
            </div>
          )}

          {error && (
            <section className={cn(ui.card, 'p-6')}>
              <p className="flex items-center gap-2 text-[15px] text-red-300"><XCircle className="h-4 w-4" /> Setup didn’t finish</p>
              <p className="mt-2 text-[13.5px] text-gray-400">{error}</p>
              <Link href="/modules/code-reviewer/github" className={cn(ui.btnOutline, 'mt-5')}>Back to setup</Link>
            </section>
          )}

          {app && (
            <section className={cn(ui.card, 'space-y-6 p-6')}>
              <div>
                <p className="flex items-center gap-2 text-[17px] text-[var(--ws-ink)]">
                  <CheckCircle2 className="h-5 w-5 text-emerald-300" /> GitHub App created
                </p>
                <p className="mt-2 text-[13.5px] text-gray-400">
                  <span className="font-mono text-gray-200">{app.slug}</span>
                  {app.owner && <> · owned by <span className="text-gray-200">{app.owner}</span></>}. Its keys are saved
                  (encrypted), and the backend is already using them.
                </p>
              </div>

              {smee && app.webhook_url && (
                <div>
                  <p className="mb-2 text-[13.5px] text-gray-300">
                    <span className="text-[var(--ws-accent-soft)]">1.</span> Run this in a terminal and keep it open while you test, so GitHub&apos;s
                    events reach your computer:
                  </p>
                  <CommandLine command={smeeCommand(app.webhook_url)} />
                </div>
              )}

              <div>
                <p className="mb-3 text-[13.5px] text-gray-300">
                  {smee && <span className="text-[var(--ws-accent-soft)]">2. </span>}
                  Install the app on the repositories you want reviewed. That links them to this workspace.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Link href="/modules/code-reviewer/github" className={ui.btnPrimary}>Connect repositories</Link>
                  {app.html_url && (
                    <a href={app.html_url} target="_blank" rel="noreferrer" className={ui.btnOutline}>
                      App on GitHub <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  )
}

export default function GitHubSetupPage() {
  return (
    <Suspense fallback={<div className="flex h-full items-center justify-center text-gray-500"><Loader2 className="h-5 w-5 animate-spin" /></div>}>
      <SetupCallback />
    </Suspense>
  )
}
