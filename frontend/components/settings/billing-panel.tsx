'use client'

import Link from 'next/link'
import { Cpu, Loader2, Receipt } from 'lucide-react'
import { BrandIcon } from '@/components/brand-icons'
import { MonoLabel } from '@/components/workspace/kit'
import { useUsage } from '@/components/settings/usage-panel'

/**
 * There is no payment system yet: ProdSuite runs on its operator's own AI keys,
 * so this tab explains who pays for what, the spend it can measure, and the limits.
 */
export default function BillingPanel() {
  const { data, error } = useUsage(30)

  return (
    <div className="space-y-6">
      <section className="ws-panel p-6">
        <MonoLabel index="01">Plan</MonoLabel>
        <div className="mt-3 flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-[19px] tracking-tight text-[var(--ws-ink)]">Self-hosted</h2>
            <p className="mt-1 max-w-xl text-[13px] leading-relaxed text-gray-400">
              This copy of ProdSuite has no subscription and no payment system, so nothing here is charged. Paid plans, invoices
              and card payments aren&apos;t built yet.
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 px-2.5 py-1 text-[12px] text-emerald-300">
            <Receipt className="h-3.5 w-3.5" /> No charges
          </span>
        </div>
      </section>

      <section className="ws-panel p-6">
        <MonoLabel index="02">AI costs</MonoLabel>
        <h2 className="mt-2 text-[17px] tracking-tight text-[var(--ws-ink)]">Who pays for the models</h2>
        {error && <p className="mt-3 text-[13px] text-red-300">{error}</p>}
        {!data && !error && <Loader2 className="mt-3 h-4 w-4 animate-spin text-gray-500" />}
        {data && (
          <>
            <p className="mt-2 flex items-center gap-2 text-[13.5px] text-gray-300">
              {data.provider.startsWith('OpenRouter') ? (
                <BrandIcon brand="openrouter" className="h-4 w-4 text-gray-300" />
              ) : data.provider.startsWith('Google') ? (
                <BrandIcon brand="gemini" className="h-4 w-4" />
              ) : (
                <Cpu className="h-4 w-4 text-gray-500" />
              )}{' '}
              {data.provider}
            </p>
            <p className="mt-2 max-w-2xl text-[13px] leading-relaxed text-gray-500">
              {data.own_keys
                ? <>Requests on this workspace&apos;s own API keys are billed by each provider to your account; check their dashboards
                  for the real totals. Anything on the included models uses the server&apos;s key. </>
                : <>This workspace uses the included models, which run on the API key set on the server. You can bring your own key from
                  Anthropic, OpenAI, Gemini and others instead. </>}
              <Link href="/modules/settings?tab=ai" className="text-gray-400 underline-offset-2 hover:underline">Manage AI models</Link>
            </p>
            <div className="mt-5 grid gap-3 sm:grid-cols-2">
              <div className="rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.015] px-4 py-3">
                <p className="text-[12px] text-gray-500">Measured spend, last 30 days</p>
                <p className="mt-1 text-[22px] tracking-tight text-[var(--ws-ink)]">${data.tokens.prompt_runs.cost_usd.toFixed(2)}</p>
                <p className="mt-1 text-[12px] text-gray-600">Prompt library runs only; other modules don&apos;t report cost yet.</p>
              </div>
              <div className="rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.015] px-4 py-3">
                <p className="text-[12px] text-gray-500">AI requests, last 30 days</p>
                <p className="mt-1 text-[22px] tracking-tight text-[var(--ws-ink)]">
                  {(data.totals.chat_messages + data.totals.code_reviews + data.totals.web_research + data.totals.prompt_runs).toLocaleString()}
                </p>
                <p className="mt-1 text-[12px] text-gray-600">
                  Chat, code review, web research and prompt runs. <Link href="/modules/settings?tab=usage" className="text-gray-400 underline-offset-2 hover:underline">See usage</Link>
                </p>
              </div>
            </div>
          </>
        )}
      </section>

      {data && (
        <section className="ws-panel p-6">
          <MonoLabel index="03">Limits</MonoLabel>
          <h2 className="mt-2 text-[17px] tracking-tight text-[var(--ws-ink)]">Limits on this server</h2>
          <p className="mt-1 text-[13px] text-gray-500">Set by whoever runs the server, in backend/.env. They protect the AI budget.</p>
          <ul className="mt-4 divide-y divide-[var(--ws-line)]/[0.05]">
            {data.limits.map(l => (
              <li key={l.label} className="flex items-center justify-between gap-4 py-2.5 text-[13.5px]">
                <span className="text-gray-300">{l.label}</span>
                <span className="shrink-0 text-[var(--ws-ink)]">
                  {l.value} <span className="text-[12px] text-gray-500">per {l.scope}</span>
                </span>
              </li>
            ))}
            {data.my_daily_ai_limit !== null && (
              <li className="flex items-center justify-between gap-4 py-2.5 text-[13.5px]">
                <span className="text-gray-300">Your AI requests (set by an owner)</span>
                <span className="shrink-0 text-[var(--ws-ink)]">{data.my_daily_ai_limit} per 24 hours</span>
              </li>
            )}
          </ul>
        </section>
      )}
    </div>
  )
}
