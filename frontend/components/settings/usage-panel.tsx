'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { formatDistanceToNow } from 'date-fns'
import { Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MonoLabel, ui } from '@/components/workspace/kit'
import { apiError, apiFetch } from '@/lib/api'

// Shape of GET /api/py/usage (backend/app/routers/usage.py)
export interface Usage {
  days: number
  since: string
  provider: string
  /** How many API keys the workspace added in Settings → AI models */
  own_keys: number
  categories: string[]
  totals: Record<string, number>
  daily: ({ date: string } & Record<string, number>)[]
  outcomes: { workflow_runs: Record<string, number>; pr_reviews: Record<string, number> }
  tokens: {
    prompt_runs: { runs: number; input: number; output: number; cost_usd: number }
    workflow_steps: { steps: number; input: number; output: number }
  }
  members: { user_id: string; name: string | null; email: string | null; requests: number; last_active: string }[] | null
  limits: { label: string; value: string; scope: string }[]
  my_daily_ai_limit: number | null
  my_ai_requests_24h: number
}

export const CATEGORY_LABELS: Record<string, string> = {
  chat_messages: 'Research chat messages',
  code_reviews: 'Code reviews',
  web_research: 'Web research',
  documents: 'Documents imported',
  prompt_runs: 'Prompt library runs',
  workflow_runs: 'Workflow runs',
  pr_reviews: 'Automatic PR reviews',
}

const PERIODS = [7, 30, 90] as const
const fmt = (n: number) => n.toLocaleString()

export function useUsage(days: number) {
  const [data, setData] = useState<Usage | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    setError(null)
    try {
      const res = await apiFetch(`/api/py/usage?days=${days}`)
      if (res.ok) setData(await res.json())
      else setError(await apiError(res, 'Could not load usage'))
    } catch {
      setError('Could not reach the server.')
    }
  }, [days])
  useEffect(() => {
    load()
  }, [load])
  return { data, error }
}

/** One series (all activity per day) as thin bars, with a hover breakdown and a table view. */
function DailyChart({ usage }: { usage: Usage }) {
  const [hover, setHover] = useState<number | null>(null)
  const days = useMemo(
    () =>
      usage.daily.map(d => {
        const counts: Record<string, number> = {}
        for (const c of usage.categories) counts[c] = d[c] || 0
        return { date: d.date, counts, total: Object.values(counts).reduce((a, b) => a + b, 0) }
      }),
    [usage]
  )
  const max = Math.max(1, ...days.map(d => d.total))
  const ticks = [max, Math.round(max / 2), 0].filter((v, i, a) => a.indexOf(v) === i)
  const label = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' })
  const h = days[hover ?? -1]

  return (
    <div>
      <div className="relative flex h-44 gap-2">
        {/* Recessive y-axis */}
        <div className="flex w-8 shrink-0 flex-col justify-between pb-5 text-right font-mono text-[10px] text-gray-600">
          {ticks.map(t => <span key={t}>{fmt(t)}</span>)}
        </div>
        <div className="relative flex-1">
          <div className="absolute inset-x-0 bottom-5 top-0 flex flex-col justify-between">
            {ticks.map(t => <div key={t} className="border-t border-[var(--ws-line)]/[0.05]" />)}
          </div>
          <div
            className="absolute inset-x-0 bottom-5 top-0 flex items-end gap-[2px]"
            role="img"
            aria-label={`Activity per day over the last ${usage.days} days; busiest day ${fmt(max)}.`}
            onMouseLeave={() => setHover(null)}
          >
            {days.map((d, i) => (
              // The hit target is the full column, wider and taller than the bar
              <div key={d.date} className="flex h-full min-w-0 flex-1 items-end" onMouseEnter={() => setHover(i)}>
                <div
                  className={cn('w-full rounded-t-[4px] transition-colors', hover === i ? 'bg-[var(--ws-accent-soft)]' : 'bg-[var(--ws-accent)]/80')}
                  style={{ height: d.total ? `${Math.max(2, (d.total / max) * 100)}%` : 0 }}
                />
              </div>
            ))}
          </div>
          <div className="absolute inset-x-0 bottom-0 flex justify-between font-mono text-[10px] text-gray-600">
            <span>{label(days[0].date)}</span>
            <span>{label(days[days.length - 1].date)}</span>
          </div>
          {h && hover !== null && (
            <div
              className="pointer-events-none absolute top-0 z-10 w-52 rounded-lg border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)]/95 p-2.5 text-[12px] shadow-xl"
              style={{ left: `clamp(0px, calc(${((hover + 0.5) / days.length) * 100}% - 104px), calc(100% - 208px))` }}
            >
              <p className="text-gray-200">{label(h.date)} · <span className="text-[var(--ws-ink)]">{fmt(h.total)}</span></p>
              <div className="mt-1.5 space-y-0.5">
                {usage.categories.filter(c => h.counts[c]).map(c => (
                  <p key={c} className="flex justify-between gap-3 text-gray-400">
                    <span className="truncate">{CATEGORY_LABELS[c] ?? c}</span>
                    <span className="text-gray-200">{fmt(h.counts[c])}</span>
                  </p>
                ))}
                {!h.total && <p className="text-gray-500">Nothing this day</p>}
              </div>
            </div>
          )}
        </div>
      </div>
      <details className="mt-3 text-[12.5px] text-gray-500">
        <summary className="cursor-pointer select-none hover:text-gray-300">View as table</summary>
        <div className="mt-2 max-h-64 overflow-auto rounded-lg border border-[var(--ws-line)]/[0.06]">
          <table className="w-full text-left">
            <thead className="sticky top-0 bg-[var(--ws-surface-0d0d0f)] text-gray-500">
              <tr>
                <th className="px-3 py-1.5 font-normal">Day</th>
                {usage.categories.map(c => <th key={c} className="px-3 py-1.5 text-right font-normal">{CATEGORY_LABELS[c] ?? c}</th>)}
              </tr>
            </thead>
            <tbody>
              {[...days].reverse().map(d => (
                <tr key={d.date} className="border-t border-[var(--ws-line)]/[0.04] text-gray-300">
                  <td className="whitespace-nowrap px-3 py-1">{label(d.date)}</td>
                  {usage.categories.map(c => <td key={c} className="px-3 py-1 text-right">{fmt(d.counts[c])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}

export default function UsagePanel() {
  const [days, setDays] = useState<(typeof PERIODS)[number]>(30)
  const { data, error } = useUsage(days)

  return (
    <div className="space-y-6">
      <section className="ws-panel p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <MonoLabel index="01">Usage</MonoLabel>
            <h2 className="mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">What this workspace used</h2>
            <p className="mt-1 text-[13px] text-gray-500">Everyone&apos;s activity in this workspace, by day (UTC).</p>
          </div>
          <div className="flex rounded-lg border border-[var(--ws-line)]/[0.08] p-0.5" role="group" aria-label="Period">
            {PERIODS.map(p => (
              <button
                key={p}
                onClick={() => setDays(p)}
                aria-pressed={days === p}
                className={cn('rounded-md px-3 py-1 text-[12.5px]', days === p ? 'bg-[var(--ws-overlay)]/[0.08] text-[var(--ws-ink)]' : 'text-gray-400 hover:text-[var(--ws-ink)]')}
              >
                {p} days
              </button>
            ))}
          </div>
        </div>

        {error && <p className="mt-6 text-[13.5px] text-red-300">{error}</p>}
        {!data && !error && <Loader2 className="mt-6 h-4 w-4 animate-spin text-gray-500" />}
        {data && (
          <>
            <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {data.categories.map(c => (
                <div key={c} className="rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.015] px-3.5 py-3">
                  <p className="text-[11.5px] text-gray-500">{CATEGORY_LABELS[c] ?? c}</p>
                  <p className="mt-1 text-[20px] tracking-tight text-[var(--ws-ink)]">{fmt(data.totals[c] || 0)}</p>
                </div>
              ))}
            </div>
            <div className="mt-6">
              <p className="mb-3 text-[13px] text-gray-300">All activity per day</p>
              <DailyChart usage={data} />
            </div>
          </>
        )}
      </section>

      {data && (
        <section className="ws-panel p-6">
          <MonoLabel index="02">Tokens</MonoLabel>
          <h2 className="mt-2 text-[17px] tracking-tight text-[var(--ws-ink)]">Model tokens</h2>
          <p className="mt-1 text-[13px] text-gray-500">
            Only counted where the AI provider reports them: Prompt library runs and AI steps in workflows. Chat, code review and
            web research don&apos;t report tokens yet.
          </p>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="text-gray-500">
                <tr>
                  <th className="py-1.5 font-normal">Source</th>
                  <th className="py-1.5 text-right font-normal">Calls</th>
                  <th className="py-1.5 text-right font-normal">Input</th>
                  <th className="py-1.5 text-right font-normal">Output</th>
                  <th className="py-1.5 text-right font-normal">Est. cost</th>
                </tr>
              </thead>
              <tbody className="text-gray-300">
                <tr className="border-t border-[var(--ws-line)]/[0.05]">
                  <td className="py-2">Prompt library</td>
                  <td className="py-2 text-right">{fmt(data.tokens.prompt_runs.runs)}</td>
                  <td className="py-2 text-right">{fmt(data.tokens.prompt_runs.input)}</td>
                  <td className="py-2 text-right">{fmt(data.tokens.prompt_runs.output)}</td>
                  <td className="py-2 text-right">${data.tokens.prompt_runs.cost_usd.toFixed(2)}</td>
                </tr>
                <tr className="border-t border-[var(--ws-line)]/[0.05]">
                  <td className="py-2">Workflow AI steps</td>
                  <td className="py-2 text-right">{fmt(data.tokens.workflow_steps.steps)}</td>
                  <td className="py-2 text-right">{fmt(data.tokens.workflow_steps.input)}</td>
                  <td className="py-2 text-right">{fmt(data.tokens.workflow_steps.output)}</td>
                  <td className="py-2 text-right text-gray-600">not tracked</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      )}

      {data?.members && (
        <section className="ws-panel p-6">
          <MonoLabel index="03">Members</MonoLabel>
          <h2 className="mt-2 text-[17px] tracking-tight text-[var(--ws-ink)]">Who used it</h2>
          <p className="mt-1 text-[13px] text-gray-500">AI requests and imports per person. Only owners see this.</p>
          {data.members.length === 0 ? (
            <p className="mt-4 text-[13px] text-gray-500">No activity in this period.</p>
          ) : (
            <ul className="mt-4 divide-y divide-[var(--ws-line)]/[0.05]">
              {data.members.map(m => (
                <li key={m.user_id} className="flex items-center justify-between gap-4 py-2.5">
                  <span className="min-w-0">
                    <span className="block truncate text-[13.5px] text-gray-200">{m.name || m.email || 'Unknown member'}</span>
                    <span className="block text-[12px] text-gray-500">
                      active {formatDistanceToNow(new Date(m.last_active), { addSuffix: true })}
                    </span>
                  </span>
                  <span className="shrink-0 text-[13.5px] text-[var(--ws-ink)]">{fmt(m.requests)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {data && data.my_daily_ai_limit !== null && (
        <p className={cn(ui.card, 'px-4 py-3 text-[13px] text-gray-400')}>
          Your limit in this workspace: {fmt(data.my_ai_requests_24h)} of {fmt(data.my_daily_ai_limit)} AI requests used in the last 24 hours.
        </p>
      )}
    </div>
  )
}
