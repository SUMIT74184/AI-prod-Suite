'use client'

import { FormEvent, useEffect, useState } from 'react'
import Link from 'next/link'
import { Check, Copy, KeyRound, Loader2, Plus, Terminal, Trash2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { apiFetch } from '@/lib/api'
import { MonoLabel, ui } from '@/components/workspace/kit'

interface Token {
  id: string
  name: string
  hint: string
  created_at: string
  expires_at: string | null
  last_used_at: string | null
  expired: boolean
}

const EXPIRY = [
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 365, label: '1 year' },
  { days: null, label: 'Never' },
]

const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '—')

function CopyLine({ text, secret }: { text: string; secret?: boolean }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className={cn('flex items-center gap-2 rounded-lg border px-3 py-2',
      secret ? 'border-emerald-400/30 bg-emerald-500/[0.06]' : 'border-[var(--ws-line)] bg-black/20')}>
      <code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap font-mono text-[12.5px] text-[var(--ws-ink)]">{text}</code>
      <button
        type="button"
        onClick={() => { navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1800) }}
        className={ui.iconBtn}
        aria-label="Copy"
      >
        {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
      </button>
    </div>
  )
}

/** Settings → Access tokens: tokens for the `lumina` command-line reviewer. */
export default function TokensPanel() {
  const [tokens, setTokens] = useState<Token[] | null>(null)
  const [name, setName] = useState('')
  const [days, setDays] = useState<number | null>(90)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [created, setCreated] = useState<{ name: string; token: string } | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)

  const load = async () => {
    try {
      const res = await apiFetch('/api/py/tokens')
      if (!res.ok) throw new Error((await res.json().catch(() => ({})))?.detail || 'Could not load tokens')
      setTokens(await res.json())
    } catch (err: any) {
      setError(err.message)
      setTokens([])
    }
  }
  useEffect(() => { load() }, [])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch('/api/py/tokens', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), expires_in_days: days }),
      })
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(body?.detail || 'Could not create the token')
      setCreated({ name: body.name, token: body.token })
      setName('')
      await load()
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const revoke = async (id: string) => {
    setConfirming(null)
    const res = await apiFetch(`/api/py/tokens/${id}`, { method: 'DELETE' })
    if (!res.ok && res.status !== 404) setError('Could not revoke the token')
    await load()
  }

  return (
    <div className="space-y-6">
      <section className="ws-panel p-6">
        <MonoLabel index="01">Access tokens</MonoLabel>
        <h2 className="mb-2 mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">Lumina command-line tool</h2>
        <p className="max-w-2xl text-[13.5px] leading-relaxed text-gray-500">
          A token lets <code className="font-mono text-[var(--ws-accent-soft)]">lumina</code> review code as you in this workspace,
          using its AI model and saving reviews to Code Reviewer history. Tokens can only run reviews and read review history:
          they can&apos;t manage members, keys, billing or other modules. Treat them like passwords.
        </p>

        <form onSubmit={create} className="mt-6 flex flex-wrap items-end gap-3">
          <label className="min-w-[220px] flex-1">
            <span className={cn(ui.mono, 'mb-2 block')}>Name</span>
            <input
              value={name}
              onChange={e => setName(e.target.value)}
              maxLength={80}
              placeholder="e.g. Work laptop"
              className="ws-field h-10 w-full px-3.5 text-[14px]"
            />
          </label>
          <label>
            <span className={cn(ui.mono, 'mb-2 block')}>Expires after</span>
            <select value={String(days)} onChange={e => setDays(e.target.value === 'null' ? null : Number(e.target.value))}
                    className="ws-field h-10 px-3 text-[13.5px]">
              {EXPIRY.map(x => <option key={String(x.days)} value={String(x.days)}>{x.label}</option>)}
            </select>
          </label>
          <button type="submit" disabled={!name.trim() || busy} className={cn(ui.btnPrimary, 'h-10')}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            Create token
          </button>
        </form>
        {error && <p role="status" className="mt-3 text-[13px] text-red-300">{error}</p>}

        {created && (
          <div className="mt-5 space-y-3 rounded-xl border border-emerald-400/25 bg-emerald-500/[0.04] p-4">
            <p className="text-[13.5px] text-[var(--ws-ink)]">
              <KeyRound className="mr-1.5 inline h-4 w-4 text-emerald-300" />
              Token <strong>{created.name}</strong> created. Copy it now — you won&apos;t be able to see it again.
            </p>
            <CopyLine text={created.token} secret />
            <p className="text-[12.5px] text-gray-500">
              Then run <code className="font-mono text-[var(--ws-accent-soft)]">lumina login</code> in your terminal and paste it.
            </p>
            <button type="button" onClick={() => setCreated(null)} className={cn(ui.btnOutline, 'py-1')}>Done</button>
          </div>
        )}

        <div className="mt-7">
          {tokens === null ? (
            <p className="flex items-center gap-2 text-[13px] text-gray-500"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading…</p>
          ) : tokens.length === 0 ? (
            <p className="text-[13px] text-gray-500">No tokens yet.</p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-[var(--ws-line)]">
              <table className="w-full text-left text-[13px]">
                <thead className="bg-white/[0.02]">
                  <tr className={ui.mono}>
                    <th className="px-4 py-2.5 font-normal">Name</th>
                    <th className="px-4 py-2.5 font-normal">Token</th>
                    <th className="px-4 py-2.5 font-normal">Last used</th>
                    <th className="px-4 py-2.5 font-normal">Expires</th>
                    <th className="px-4 py-2.5" />
                  </tr>
                </thead>
                <tbody>
                  {tokens.map(t => (
                    <tr key={t.id} className="border-t border-[var(--ws-line)]">
                      <td className="px-4 py-3 text-[var(--ws-ink)]">{t.name}</td>
                      <td className="px-4 py-3 font-mono text-[12px] text-gray-500">{t.hint}</td>
                      <td className="px-4 py-3 text-gray-500">{t.last_used_at ? fmt(t.last_used_at) : 'Never'}</td>
                      <td className="px-4 py-3">
                        {t.expired ? <span className="text-red-300">Expired {fmt(t.expires_at)}</span>
                          : <span className="text-gray-500">{t.expires_at ? fmt(t.expires_at) : 'Never'}</span>}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {confirming === t.id ? (
                          <span className="inline-flex items-center gap-2">
                            <button type="button" onClick={() => revoke(t.id)} className={cn(ui.btnDanger, 'py-1')}>Revoke</button>
                            <button type="button" onClick={() => setConfirming(null)} className={cn(ui.btnOutline, 'py-1')}>Cancel</button>
                          </span>
                        ) : (
                          <button type="button" onClick={() => setConfirming(t.id)} className={ui.iconBtn} aria-label={`Revoke ${t.name}`}>
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <section className="ws-panel p-6">
        <MonoLabel index="02">Set up</MonoLabel>
        <h2 className="mb-4 mt-2 flex items-center gap-2 text-[19px] tracking-tight text-[var(--ws-ink)]">
          <Terminal className="h-4 w-4 text-[var(--ws-accent-soft)]" /> Install and log in
        </h2>
        <ol className="space-y-4 text-[13.5px] text-gray-500">
          <li>
            <p className="mb-2">1. Install the command (Node.js 18+), from this project&apos;s <code className="font-mono">frontend</code> folder:</p>
            <CopyLine text="cd frontend && pnpm install && npm link" />
          </li>
          <li>
            <p className="mb-2">2. Log in with a token from above:</p>
            <CopyLine text="lumina login" />
            <p className="mt-1.5 text-[12px]">Not on this computer&apos;s default server? Add <code className="font-mono">--server https://your-api-host</code>.</p>
          </li>
          <li>
            <p className="mb-2">3. Review:</p>
            <CopyLine text="lumina diff        # your uncommitted changes" />
            <div className="h-2" />
            <CopyLine text="lumina review src/ # files or folders" />
          </li>
        </ol>
        <p className="mt-5 text-[13px]">
          <Link href="/modules/code-reviewer/docs#cli" className="text-[var(--ws-accent-soft)] underline decoration-white/20 underline-offset-4">
            All commands and options →
          </Link>
        </p>
      </section>
    </div>
  )
}
