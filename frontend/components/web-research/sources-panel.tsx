'use client'

import { ArrowUpRight, FileText, GraduationCap, Globe, Newspaper } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MonoLabel } from '@/components/workspace/kit'
import type { FurtherReading, SourceCard } from '@/lib/web-research'

const KIND: Record<string, { label: string; icon: typeof Globe; tone: string }> = {
  paper: { label: 'Paper', icon: GraduationCap, tone: 'text-violet-300 border-violet-400/25 bg-violet-500/10' },
  pdf: { label: 'PDF', icon: FileText, tone: 'text-sky-300 border-sky-400/25 bg-sky-500/10' },
  news: { label: 'News', icon: Newspaper, tone: 'text-amber-300 border-amber-400/25 bg-amber-500/10' },
  web: { label: 'Web', icon: Globe, tone: 'text-gray-300 border-[var(--ws-line)]/10 bg-[var(--ws-overlay)]/[0.03]' },
}

export function KindBadge({ kind }: { kind: string }) {
  const k = KIND[kind] ?? KIND.web
  return (
    <span className={cn('inline-flex items-center gap-1 rounded-full border px-1.5 py-px font-mono text-[9.5px] uppercase tracking-wider', k.tone)}>
      <k.icon className="h-2.5 w-2.5" />
      {k.label}
    </span>
  )
}

function meta(s: SourceCard): string {
  const bits: string[] = []
  if (s.authors?.length) bits.push(s.authors.slice(0, 3).join(', ') + (s.authors.length > 3 ? ' et al.' : ''))
  if (s.venue) bits.push(s.venue)
  if (s.published) bits.push(s.published.slice(0, 10))
  else if (s.year) bits.push(String(s.year))
  if (s.citations != null) bits.push(`${s.citations.toLocaleString()} citations`)
  if (s.word_count) bits.push(`${s.word_count.toLocaleString()} words read`)
  return bits.join(' · ')
}

/** Every source the agent read, with the details a researcher needs to judge it. */
export function SourcesPanel({ sources, cited, further }: { sources: SourceCard[]; cited: Set<string>; further: FurtherReading[] }) {
  return (
    <div className="mx-auto max-w-3xl px-6 py-8">
      <MonoLabel index="◆">Sources read · {sources.length}</MonoLabel>
      <p className="mt-2 text-[13px] text-gray-500">
        Every claim in the report cites one of these by its id. Sources marked “not cited” were read but not used.
      </p>
      <ol className="mt-5 space-y-2.5">
        {sources.map(s => (
          <li key={s.id} id={`source-${s.id}`}
              className="group rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] p-3.5 transition-colors hover:border-[var(--ws-line)]/[0.14]">
            <div className="flex items-start gap-3">
              <span className="mt-0.5 shrink-0 rounded-md border border-[var(--ws-accent)]/30 bg-[var(--ws-accent)]/10 px-1.5 py-0.5 font-mono text-[11px] text-[var(--ws-accent-soft)]">
                {s.id}
              </span>
              <div className="min-w-0 flex-1">
                <a href={s.url} target="_blank" rel="noopener noreferrer"
                   className="flex items-start gap-1.5 text-[14px] leading-snug text-gray-100 hover:text-[var(--ws-ink)]">
                  <span className="line-clamp-2">{s.title}</span>
                  <ArrowUpRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gray-600 group-hover:text-[var(--ws-accent-soft)]" />
                </a>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                  <KindBadge kind={s.kind} />
                  <span className="font-mono text-[10.5px] text-gray-500">{s.site}</span>
                  {s.seed && <span className="rounded-full border border-emerald-400/25 bg-emerald-500/10 px-1.5 py-px font-mono text-[9.5px] uppercase tracking-wider text-emerald-300">Primary</span>}
                  {s.abstract_only && <span className="rounded-full border border-[var(--ws-line)]/10 px-1.5 py-px font-mono text-[9.5px] uppercase tracking-wider text-gray-500">Abstract only</span>}
                  {cited.size > 0 && !cited.has(s.id) && <span className="font-mono text-[9.5px] uppercase tracking-wider text-gray-600">not cited</span>}
                </div>
                {meta(s) && <p className="mt-1.5 text-[12px] text-gray-500">{meta(s)}</p>}
                {s.query && <p className="mt-1 truncate font-mono text-[10.5px] text-gray-600">found via “{s.query}”</p>}
              </div>
            </div>
          </li>
        ))}
      </ol>

      {further.length > 0 && (
        <div className="mt-10">
          <MonoLabel index="+">Further reading · found, not analysed</MonoLabel>
          <ul className="mt-4 space-y-1.5">
            {further.map(f => (
              <li key={f.url}>
                <a href={f.url} target="_blank" rel="noopener noreferrer"
                   className="block rounded-lg px-3 py-2 transition-colors hover:bg-[var(--ws-overlay)]/[0.03]">
                  <span className="block truncate text-[13px] text-gray-300">{f.title}</span>
                  <span className="block truncate font-mono text-[10.5px] text-gray-600">{f.site}{f.snippet ? ` — ${f.snippet}` : ''}</span>
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
