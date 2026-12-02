'use client'

import { FormEvent, useEffect, useState } from 'react'
import { Check, Loader2, Lock, ShieldCheck } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MonoLabel, ui } from '@/components/workspace/kit'
import { apiError, apiFetch } from '@/lib/api'
import { usePolicy, type Policy } from '@/lib/policy'

function Toggle({ checked, onChange, disabled, label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors disabled:opacity-50',
        checked ? 'border-[var(--ws-accent)]/60 bg-[var(--ws-accent)]/70' : 'border-[var(--ws-line)]/[0.12] bg-[var(--ws-overlay)]/[0.06]'
      )}
    >
      <span className={cn('h-3.5 w-3.5 rounded-full bg-[var(--ws-button)] transition-transform', checked ? 'translate-x-[18px]' : 'translate-x-[3px]')} />
    </button>
  )
}
export { Toggle }

/** What a member sees: the rules that apply to them, read-only. */
function MemberView({ policy }: { policy: Policy }) {
  const off = policy.modules.filter(m => policy.disabled_modules.includes(m.id))
  return (
    <section className="ws-panel p-6">
      <MonoLabel index="01">Parental controls</MonoLabel>
      <h2 className="mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">Rules in this workspace</h2>
      <p className="mt-1 text-[13px] text-gray-500">Set by the workspace owners. Only owners can change them.</p>
      <dl className="mt-5 space-y-4 text-[13.5px]">
        <div>
          <dt className="text-gray-500">Modules turned off for you</dt>
          <dd className="mt-1 text-gray-200">{off.length ? off.map(m => m.label).join(', ') : 'None'}</dd>
        </div>
        <div>
          <dt className="text-gray-500">Blocked sites</dt>
          <dd className="mt-1 text-gray-200">{policy.blocked_domains.length ? policy.blocked_domains.join(', ') : 'None'}</dd>
        </div>
        <div>
          <dt className="text-gray-500">AI requests</dt>
          <dd className="mt-1 text-gray-200">
            {policy.daily_ai_limit === null
              ? 'No limit'
              : `${policy.my_ai_requests_24h} of ${policy.daily_ai_limit} used in the last 24 hours`}
          </dd>
        </div>
      </dl>
    </section>
  )
}

export default function ParentalPanel() {
  const { policy, setPolicy } = usePolicy()
  const [disabled, setDisabled] = useState<string[]>([])
  const [sites, setSites] = useState('')
  const [limitOn, setLimitOn] = useState(false)
  const [limit, setLimit] = useState('50')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    if (!policy) return
    setDisabled(policy.disabled_modules)
    setSites(policy.blocked_domains.join('\n'))
    setLimitOn(policy.daily_ai_limit !== null)
    if (policy.daily_ai_limit !== null) setLimit(String(policy.daily_ai_limit))
  }, [policy?.updated_at, policy === null]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!policy) {
    return (
      <section className="ws-panel p-6">
        <Loader2 className="h-4 w-4 animate-spin text-gray-500" />
      </section>
    )
  }
  if (!policy.can_edit) return <MemberView policy={policy} />

  const siteList = sites.split(/[\n,]/).map(s => s.trim()).filter(Boolean)

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setMessage(null)
    try {
      const res = await apiFetch('/api/py/workspaces/current/policy', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          disabled_modules: disabled,
          blocked_domains: siteList,
          daily_ai_limit: limitOn ? Number(limit) : null,
        }),
      })
      if (!res.ok) {
        setMessage({ ok: false, text: await apiError(res, 'Could not save') })
        return
      }
      setPolicy(await res.json())
      setMessage({ ok: true, text: 'Saved. The rules apply right away.' })
    } catch {
      setMessage({ ok: false, text: 'Could not reach the server.' })
    } finally {
      setBusy(false)
    }
  }

  const personal = policy.workspace_kind === 'personal'

  return (
    <form onSubmit={save} className="space-y-6">
      <section className="ws-panel p-6">
        <MonoLabel index="01">Parental controls</MonoLabel>
        <h2 className="mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">Control what members can do</h2>
        <p className="mt-1 max-w-2xl text-[13px] leading-relaxed text-gray-500">
          Rules for everyone in this workspace who isn&apos;t an owner. They&apos;re enforced by the server, not just hidden in the
          app. Owners are never locked out, so you can always change them back.
        </p>
        {personal && (
          <p className="mt-4 flex items-start gap-2 rounded-lg border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.02] px-3 py-2 text-[12.5px] text-gray-400">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            This is your personal workspace, so only you are in it. Module and request rules matter in a team workspace; blocked
            sites apply to you here too.
          </p>
        )}
      </section>

      <section className="ws-panel p-6">
        <h3 className="text-[16px] tracking-tight text-[var(--ws-ink)]">Modules members can use</h3>
        <ul className="mt-4 divide-y divide-[var(--ws-line)]/[0.05]">
          {policy.modules.map(m => {
            const on = !disabled.includes(m.id)
            return (
              <li key={m.id} className="flex items-center justify-between gap-4 py-2.5">
                <span className="flex items-center gap-2 text-[13.5px] text-gray-200">
                  {!on && <Lock className="h-3.5 w-3.5 text-gray-500" />} {m.label}
                </span>
                <span className="flex items-center gap-3">
                  <span className="text-[12px] text-gray-500">{on ? 'Allowed' : 'Turned off'}</span>
                  <Toggle
                    label={`Allow ${m.label}`}
                    checked={on}
                    onChange={v => setDisabled(d => (v ? d.filter(x => x !== m.id) : [...d, m.id]))}
                  />
                </span>
              </li>
            )
          })}
        </ul>
      </section>

      <section className="ws-panel p-6">
        <h3 className="text-[16px] tracking-tight text-[var(--ws-ink)]">Blocked sites</h3>
        <p className="mt-1 text-[13px] text-gray-500">
          Never searched or read by Web Research, and can&apos;t be imported into the Research Assistant. Subdomains are blocked
          too. Applies to everyone, owners included.
        </p>
        <textarea
          value={sites}
          onChange={e => setSites(e.target.value)}
          rows={5}
          spellCheck={false}
          aria-label="Blocked sites, one per line"
          placeholder={'example.com\nreddit.com'}
          className="ws-field mt-3 w-full px-3.5 py-2.5 font-mono text-[12.5px]"
        />
        <p className={cn('mt-1.5 text-[12px]', siteList.length > policy.max_blocked_domains ? 'text-red-300' : 'text-gray-600')}>
          One per line. {siteList.length} of {policy.max_blocked_domains}.
        </p>
      </section>

      <section className="ws-panel p-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3 className="text-[16px] tracking-tight text-[var(--ws-ink)]">Limit AI requests</h3>
            <p className="mt-1 text-[13px] text-gray-500">
              How many chat messages, code reviews, research runs and prompt runs each member can start in any 24 hours.
            </p>
          </div>
          <Toggle label="Limit AI requests" checked={limitOn} onChange={setLimitOn} />
        </div>
        {limitOn && (
          <label className="mt-4 flex items-center gap-3 text-[13.5px] text-gray-300">
            <input
              type="number"
              min={1}
              max={10000}
              required
              value={limit}
              onChange={e => setLimit(e.target.value)}
              className="ws-field h-9 w-28 px-3 text-[13.5px]"
            />
            requests per member per 24 hours
          </label>
        )}
      </section>

      <div className="flex items-center gap-3">
        <button type="submit" disabled={busy} className={ui.btnPrimary}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Save rules
        </button>
        {message && (
          <p role="status" className={cn('text-[13px]', message.ok ? 'text-emerald-300' : 'text-red-300')}>
            {message.text}
          </p>
        )}
      </div>
    </form>
  )
}
