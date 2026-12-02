'use client'

import { FormEvent, useMemo, useState } from 'react'
import { Check, Copy, ExternalLink, Loader2, Radio, ShieldCheck } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MonoLabel, ui } from '@/components/workspace/kit'
import { apiError, apiFetch } from '@/lib/api'

const BACKEND_WEBHOOK = 'http://localhost:8000/api/py/github/webhook'

function isLocal() {
  if (typeof window === 'undefined') return true
  const h = window.location.hostname
  return h === 'localhost' || h === '127.0.0.1' || h.endsWith('.local')
}

/** Copyable one-line command. */
export function CommandLine({ command }: { command: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="flex items-center gap-2 rounded-xl border border-white/[0.08] bg-black/50 px-3 py-2">
      <code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap font-mono text-[12px] text-gray-200">{command}</code>
      <button
        type="button"
        onClick={async () => {
          await navigator.clipboard.writeText(command)
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        }}
        className={ui.iconBtn}
        aria-label="Copy command"
      >
        {copied ? <Check className="h-3.5 w-3.5 text-emerald-300" /> : <Copy className="h-3.5 w-3.5" />}
      </button>
    </div>
  )
}

export function smeeCommand(webhookUrl: string) {
  return `npx smee-client --url ${webhookUrl} --target ${BACKEND_WEBHOOK}`
}

/** Shown on the PR reviews page when no GitHub App is configured yet. */
export default function GitHubAppSetup({ canSetup, encryptionReady }: { canSetup: boolean; encryptionReady: boolean }) {
  const suffix = useMemo(() => Math.random().toString(36).slice(2, 6), [])
  const local = isLocal()
  const [name, setName] = useState(`ProdSuite Reviewer ${suffix}`)
  const [owner, setOwner] = useState<'personal' | 'org'>('personal')
  const [org, setOrg] = useState('')
  const [isPublic, setIsPublic] = useState(false)
  const [webhook, setWebhook] = useState(() =>
    typeof window !== 'undefined' && !local ? `${window.location.origin}/api/py/github/webhook` : ''
  )
  const [busy, setBusy] = useState<'smee' | 'create' | null>(null)
  const [error, setError] = useState('')

  if (!canSetup) {
    return (
      <section className={cn(ui.card, 'p-6')}>
        <MonoLabel index="01">GitHub App</MonoLabel>
        <h2 className="mt-2 text-[19px] tracking-tight text-white">Not set up yet</h2>
        <p className="mt-2 max-w-xl text-[13.5px] leading-relaxed text-gray-400">
          Before anyone can connect repositories, a platform admin has to create the GitHub App once, from this page.
          Ask your admin to open <span className="text-gray-200">Code Reviewer → Connect GitHub</span>.
        </p>
        <p className="mt-3 text-[12px] text-gray-600">
          Admins are the verified emails listed in ADMIN_EMAILS in backend/.env.
        </p>
      </section>
    )
  }

  const createSmee = async () => {
    setBusy('smee')
    setError('')
    const res = await apiFetch('/api/py/github/setup/smee', { method: 'POST' })
    if (res.ok) setWebhook((await res.json()).url)
    else setError(await apiError(res, 'Could not create a smee.io channel.'))
    setBusy(null)
  }

  const create = async (e: FormEvent) => {
    e.preventDefault()
    setBusy('create')
    setError('')
    const res = await apiFetch('/api/py/github/setup/manifest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: name.trim(),
        webhook_url: webhook.trim(),
        public: isPublic,
        organization: owner === 'org' ? org.trim() : null,
      }),
    })
    if (!res.ok) {
      setError(await apiError(res, 'Could not start the GitHub App setup.'))
      setBusy(null)
      return
    }
    const { post_url, manifest } = await res.json()
    // GitHub's manifest flow needs a real form POST from the browser
    const form = document.createElement('form')
    form.method = 'POST'
    form.action = post_url
    const input = document.createElement('input')
    input.type = 'hidden'
    input.name = 'manifest'
    input.value = manifest
    form.appendChild(input)
    document.body.appendChild(form)
    form.submit()
  }

  return (
    <form onSubmit={create} className={cn(ui.card, 'p-6')}>
      <MonoLabel index="01">Set up the GitHub App</MonoLabel>
      <h2 className="mt-2 text-[19px] tracking-tight text-white">Create the app on GitHub, one time</h2>
      <p className="mt-2 max-w-2xl text-[13.5px] leading-relaxed text-gray-400">
        Pull request reviews run through a GitHub App, so reviews come from a bot and only the repositories you choose are
        shared. Click Create and GitHub opens with every setting filled in. Confirm there, and you&apos;re sent back here with
        the app ready. Its keys are stored encrypted; nothing to paste into .env.
      </p>

      {!encryptionReady && (
        <p className="mt-4 rounded-lg border border-amber-400/20 bg-amber-500/[0.05] px-3 py-2 text-[12.5px] text-amber-200">
          SECRETS_ENCRYPTION_KEY isn&apos;t set in backend/.env, so the app&apos;s private key can&apos;t be stored. Set it and
          restart the backend.
        </p>
      )}

      <div className="mt-6 grid gap-5 md:grid-cols-2">
        <div>
          <label htmlFor="gh-app-name" className={cn(ui.mono, 'mb-2 block')}>App name</label>
          <input
            id="gh-app-name"
            value={name}
            maxLength={34}
            onChange={e => setName(e.target.value)}
            className="ws-field h-10 w-full px-3.5 text-[14px]"
          />
          <p className="mt-1.5 text-[12px] text-gray-600">Must be unique on GitHub. Reviews are posted as name[bot].</p>
        </div>

        <fieldset>
          <legend className={cn(ui.mono, 'mb-2')}>Owned by</legend>
          <div className="flex gap-4 text-[13.5px] text-gray-300">
            <label className="flex cursor-pointer items-center gap-2">
              <input type="radio" className="accent-[#ff7a17]" checked={owner === 'personal'} onChange={() => setOwner('personal')} />
              My GitHub account
            </label>
            <label className="flex cursor-pointer items-center gap-2">
              <input type="radio" className="accent-[#ff7a17]" checked={owner === 'org'} onChange={() => setOwner('org')} />
              An organization
            </label>
          </div>
          {owner === 'org' && (
            <input
              value={org}
              onChange={e => setOrg(e.target.value)}
              placeholder="organization-login"
              aria-label="GitHub organization"
              required
              className="ws-field mt-2 h-9 w-full px-3 text-[13.5px]"
            />
          )}
        </fieldset>
      </div>

      <div className="mt-5">
        <label htmlFor="gh-webhook" className={cn(ui.mono, 'mb-2 block')}>Webhook URL (where GitHub sends pull request events)</label>
        <div className="flex flex-wrap gap-2">
          <input
            id="gh-webhook"
            type="url"
            required
            value={webhook}
            onChange={e => setWebhook(e.target.value)}
            placeholder={local ? 'https://smee.io/…' : 'https://your-domain/api/py/github/webhook'}
            className="ws-field h-10 min-w-[260px] flex-1 px-3.5 font-mono text-[12.5px]"
          />
          {local && (
            <button type="button" onClick={createSmee} disabled={busy !== null} className={ui.btnOutline}>
              {busy === 'smee' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Radio className="h-3.5 w-3.5" />}
              Create a smee.io channel
            </button>
          )}
        </div>
        {local ? (
          <p className="mt-1.5 text-[12px] leading-relaxed text-gray-600">
            GitHub can&apos;t reach localhost. A free smee.io channel relays its events to your machine; you&apos;ll get the
            one command to run after setup.
          </p>
        ) : (
          <p className="mt-1.5 text-[12px] text-gray-600">Must be reachable from the internet.</p>
        )}
      </div>

      <label className="mt-5 flex cursor-pointer items-start gap-2.5 text-[13.5px] text-gray-300">
        <input type="checkbox" className="mt-1 h-3.5 w-3.5 accent-[#ff7a17]" checked={isPublic} onChange={e => setIsPublic(e.target.checked)} />
        <span>
          Allow other GitHub accounts and organizations to install it
          <span className="block text-[12px] text-gray-600">Leave off to install only on the account that owns the app.</span>
        </span>
      </label>

      <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[12px] text-gray-500">
        <span className="flex items-center gap-1.5"><ShieldCheck className="h-3.5 w-3.5 text-emerald-300" /> Pull requests: read &amp; write</span>
        <span className="flex items-center gap-1.5"><ShieldCheck className="h-3.5 w-3.5 text-emerald-300" /> Code: read-only</span>
        <span className="flex items-center gap-1.5"><ShieldCheck className="h-3.5 w-3.5 text-emerald-300" /> Event: pull request</span>
      </div>

      {error && <p role="alert" className="mt-4 text-[13px] text-red-300">{error}</p>}

      <div className="mt-6 flex items-center gap-3">
        <button type="submit" disabled={busy !== null || !encryptionReady || !name.trim() || !webhook.trim()} className={ui.btnPrimary}>
          {busy === 'create' ? <Loader2 className="h-4 w-4 animate-spin" /> : <ExternalLink className="h-4 w-4" />}
          Create GitHub App
        </button>
        <span className="text-[12px] text-gray-600">Opens github.com</span>
      </div>
    </form>
  )
}
