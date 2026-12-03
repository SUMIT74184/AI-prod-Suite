'use client'

// Building blocks shared by the in-app module guides (app/modules/*/docs/page.tsx).

import { ComponentType, ReactNode, useState } from 'react'
import Link from 'next/link'
import { AlertTriangle, ArrowLeft, ArrowRight, Check, Copy, Shield, Terminal } from 'lucide-react'

export function CopyBlock({ code, language = 'bash' }: { code: string; language?: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="group relative overflow-hidden rounded-xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-surface-0c0d0f)]">
      <div className="flex items-center justify-between border-b border-[var(--ws-line)]/[0.06] px-4 py-2">
        <span className="flex items-center gap-2 font-mono text-[10.5px] uppercase tracking-[0.14em] text-gray-500">
          <Terminal className="h-3 w-3" />
          {language}
        </span>
        <button
          onClick={() => {
            navigator.clipboard.writeText(code)
            setCopied(true)
            setTimeout(() => setCopied(false), 2000)
          }}
          className="flex items-center gap-1.5 rounded-full px-2 py-0.5 font-mono text-[10.5px] uppercase tracking-wider text-gray-500 transition-colors hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)]"
        >
          {copied ? <><Check className="h-3 w-3 text-emerald-400" /> <span className="text-emerald-400">Copied</span></> : <><Copy className="h-3 w-3" /> Copy</>}
        </button>
      </div>
      <pre className="overflow-x-auto whitespace-pre-wrap p-4 font-mono text-[12.5px] leading-relaxed text-gray-300">{code}</pre>
    </div>
  )
}

export function SectionTitle({ index, children }: { index: string; children: ReactNode }) {
  return (
    <div className="mb-5 flex items-center gap-3 font-mono text-[11px] uppercase tracking-[0.18em] text-gray-500">
      <span className="text-[var(--ws-accent-soft)]">{index}</span>
      <span className="h-px w-8 bg-[var(--ws-overlay)]/15" />
      {children}
    </div>
  )
}

export function Section({ id, index, title, children }: { id: string; index: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="mb-16 scroll-mt-8">
      <SectionTitle index={index}>{title}</SectionTitle>
      <div className="space-y-4 text-[14px] leading-relaxed text-gray-400">{children}</div>
    </section>
  )
}

/** Inline code. */
export function C({ children }: { children: ReactNode }) {
  return <code className="rounded-md border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.04] px-1.5 py-0.5 font-mono text-[12.5px] text-[var(--ws-accent-soft)]">{children}</code>
}

/** Sub-heading inside a section. */
export function H({ children }: { children: ReactNode }) {
  return <h3 className="pt-2 text-[16px] tracking-tight text-[var(--ws-ink)]">{children}</h3>
}

/** The name of a button, tab or menu item as it appears on screen. */
export function B({ children }: { children: ReactNode }) {
  return <span className="text-[var(--ws-ink)]">{children}</span>
}

/** An in-app link styled for body text. */
export function A({ href, children }: { href: string; children: ReactNode }) {
  return href.startsWith('#')
    ? <a href={href} className="text-[var(--ws-accent-soft)] hover:underline">{children}</a>
    : <Link href={href} className="text-[var(--ws-accent-soft)] hover:underline">{children}</Link>
}

export function Note({ tone = 'info', children }: { tone?: 'info' | 'warn'; children: ReactNode }) {
  return (
    <div className={tone === 'warn'
      ? 'flex gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.05] p-4 text-[13.5px] text-amber-100/90'
      : 'flex gap-3 rounded-xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.02] p-4 text-[13.5px] text-gray-300'}>
      {tone === 'warn' ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" /> : <Shield className="mt-0.5 h-4 w-4 shrink-0 text-[#c4b5fd]" />}
      <div>{children}</div>
    </div>
  )
}

export function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-[var(--ws-line)]/[0.08]">
      <table className="w-full text-[13.5px]">
        <thead className="bg-[var(--ws-overlay)]/[0.03]">
          <tr className="border-b border-[var(--ws-line)]/[0.08]">
            {head.map(h => (
              <th key={h} className="px-4 py-3 text-left font-mono text-[10.5px] font-normal uppercase tracking-[0.14em] text-gray-500">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={i < rows.length - 1 ? 'border-b border-[var(--ws-line)]/[0.05]' : ''}>
              {r.map((cell, j) => (
                <td key={j} className={j === 0 ? 'whitespace-nowrap px-4 py-3 text-gray-200' : 'px-4 py-3 text-gray-400'}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Steps({ children }: { children: ReactNode }) {
  return <ol className="list-decimal space-y-1.5 pl-5">{children}</ol>
}

export function Bullets({ children }: { children: ReactNode }) {
  return <ul className="list-disc space-y-1.5 pl-5">{children}</ul>
}

/** Question → answer list for a Troubleshooting section. */
export function Faq({ items }: { items: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="space-y-5">
      {items.map(([q, a]) => (
        <div key={q}>
          <dt className="text-[14.5px] text-[var(--ws-ink)]">{q}</dt>
          <dd className="mt-1">{a}</dd>
        </div>
      ))}
    </dl>
  )
}

export type DocCard = { icon: ComponentType<{ className?: string; strokeWidth?: number }>; title: string; body: string; anchor: string }

/**
 * The frame of a module guide: back link, hero, overview cards, contents, the sections, and a closing call to action.
 * `toc` lists [section id, label] in page order; sections number themselves 01, 02… to match.
 */
export function DocsPage({
  module, moduleHref, title, intro, cards, toc, ctaText, ctaLabel, children,
}: {
  module: string
  moduleHref: string
  title: string
  intro: ReactNode
  cards: DocCard[]
  toc: readonly (readonly [string, string])[]
  ctaText: ReactNode
  ctaLabel: string
  children: ReactNode
}) {
  return (
    <div className="flex-1 overflow-y-auto bg-[var(--ws-surface-0a0a0a)]">
      <div className="relative">
        <div className="lab-grid-bg lab-grid-fade pointer-events-none absolute inset-x-0 top-0 h-[420px] opacity-70" />
        <div className="pointer-events-none absolute left-1/2 top-10 h-64 w-[640px] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,rgba(var(--ws-accent-rgb),0.14),rgba(124,58,237,0.07),transparent)] blur-2xl" />

        <div className="relative mx-auto max-w-3xl px-6 py-10">
          <div className="mb-12 flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px]">
            <Link href="/modules/docs" className="group inline-flex items-center gap-2 text-gray-500 transition-colors hover:text-[var(--ws-ink)]">
              <ArrowLeft className="h-3.5 w-3.5 transition-transform group-hover:-translate-x-0.5" />
              All docs
            </Link>
            <Link href={moduleHref} className="text-gray-500 transition-colors hover:text-[var(--ws-ink)]">Open {module}</Link>
          </div>

          <div className="lab-enter mb-10">
            <SectionTitle index="DOCS">{module}</SectionTitle>
            <h1 className="text-[44px] leading-[1.04] tracking-[-0.035em] text-[var(--ws-ink)]">
              {title} <span className="text-[var(--ws-accent-soft)]">docs</span>
            </h1>
            <p className="mt-5 max-w-xl text-[16px] leading-relaxed text-gray-400">{intro}</p>
          </div>

          <div className="lab-enter mb-10 grid grid-cols-1 gap-px overflow-hidden rounded-2xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.06] sm:grid-cols-2" style={{ animationDelay: '100ms' }}>
            {cards.map(c => (
              <a key={c.title} href={c.anchor} className="group flex flex-col gap-2 bg-[var(--ws-surface-0b0b0c)] p-5 transition-colors hover:bg-[var(--ws-surface-111113)]">
                <c.icon className="h-4 w-4 text-[var(--ws-accent-soft)]" strokeWidth={1.75} />
                <h3 className="text-[15px] tracking-tight text-[var(--ws-ink)]">{c.title}</h3>
                <p className="text-[13px] leading-relaxed text-gray-500">{c.body}</p>
                <span className="mt-auto pt-1 text-[12.5px] text-gray-400 group-hover:text-[var(--ws-ink)]">Read how</span>
              </a>
            ))}
          </div>

          <nav aria-label="On this page" className="mb-16 rounded-2xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.02] p-5">
            <p className="mb-3 font-mono text-[10.5px] uppercase tracking-[0.16em] text-gray-500">On this page</p>
            <ol className="grid gap-x-6 gap-y-1.5 text-[13.5px] sm:grid-cols-2">
              {toc.map(([id, label], i) => (
                <li key={id}>
                  <a href={`#${id}`} className="text-gray-400 hover:text-[var(--ws-ink)]">
                    <span className="mr-2 font-mono text-[11px] text-[var(--ws-accent-soft)]">{String(i + 1).padStart(2, '0')}</span>{label}
                  </a>
                </li>
              ))}
            </ol>
          </nav>

          {children}

          <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-[var(--ws-line)]/[0.08] bg-gradient-to-br from-[var(--ws-accent)]/[0.08] via-transparent to-transparent p-6">
            <p className="text-[18px] tracking-tight text-[var(--ws-ink)]">{ctaText}</p>
            <Link href={moduleHref} className="group inline-flex items-center gap-2 rounded-full bg-[var(--ws-button)] px-5 py-2 text-[13.5px] text-[var(--ws-button-foreground)] transition-all hover:bg-[var(--ws-accent-soft)]">
              {ctaLabel}
              <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
            </Link>
          </div>
        </div>
      </div>
    </div>
  )
}

/** Section index for the n-th entry of a guide's contents (1 → "01"). */
export const idx = (n: number) => String(n).padStart(2, '0')
