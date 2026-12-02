'use client'

import { useState } from 'react'
import { BookOpenCheck, ChevronDown, FileSearch, GraduationCap, Lightbulb, Newspaper, Scale, Sparkles, type LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { DEPTHS, MODES, TIME_RANGES, type ResearchMode, type ResearchOptions } from '@/lib/web-research'

export const MODE_ICONS: Record<ResearchMode, LucideIcon> = {
  auto: Sparkles,
  general: FileSearch,
  paper: GraduationCap,
  compare: Scale,
  news: Newspaper,
  explain: Lightbulb,
}

/** Choose the kind of document the agent writes. */
export function ModePicker({ value, onChange }: { value: ResearchMode; onChange: (m: ResearchMode) => void }) {
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {MODES.map(m => {
        const Icon = MODE_ICONS[m.id]
        const active = value === m.id
        return (
          <button
            key={m.id}
            type="button"
            onClick={() => onChange(m.id)}
            aria-pressed={active}
            className={cn(
              'flex items-start gap-2.5 rounded-xl border p-3 text-left transition-all',
              active
                ? 'border-[var(--ws-accent)]/50 bg-[var(--ws-accent)]/[0.07] shadow-[0_0_24px_-12px_rgba(var(--ws-accent-rgb),0.6)]'
                : 'border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] hover:border-[var(--ws-line)]/20'
            )}
          >
            <Icon className={cn('mt-0.5 h-4 w-4 shrink-0', active ? 'text-[var(--ws-accent-soft)]' : 'text-gray-500')} strokeWidth={1.6} />
            <span className="min-w-0">
              <span className={cn('block text-[13px]', active ? 'text-[var(--ws-ink)]' : 'text-gray-300')}>{m.label}</span>
              <span className="mt-0.5 block text-[11.5px] leading-snug text-gray-500">{m.blurb}</span>
            </span>
          </button>
        )
      })}
    </div>
  )
}

function Segmented<T extends string>({ items, value, onChange }: {
  items: { id: T; label: string; blurb?: string }[]
  value: T
  onChange: (v: T) => void
}) {
  return (
    <div className="inline-flex flex-wrap items-center gap-0.5 rounded-full border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] p-0.5">
      {items.map(i => (
        <button
          key={i.id}
          type="button"
          title={i.blurb}
          onClick={() => onChange(i.id)}
          className={cn('rounded-full px-3 py-1 text-[12px] transition-colors',
            value === i.id ? 'bg-[var(--ws-button)] text-[var(--ws-button-foreground)]' : 'text-gray-400 hover:text-[var(--ws-ink)]')}
        >
          {i.label}
        </button>
      ))}
    </div>
  )
}

/** Depth, recency, scholarly sources and domain filters. */
export function OptionsBar({ options, onChange }: { options: ResearchOptions; onChange: (o: ResearchOptions) => void }) {
  const [advanced, setAdvanced] = useState(options.include_domains.length > 0 || options.exclude_domains.length > 0)
  const set = (patch: Partial<ResearchOptions>) => onChange({ ...options, ...patch })
  const depth = DEPTHS.find(d => d.id === options.depth)
  const academicForced = options.mode === 'paper'

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        <label className="flex items-center gap-2.5">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-gray-600">Depth</span>
          <Segmented items={DEPTHS} value={options.depth} onChange={v => set({ depth: v })} />
          <span className="hidden text-[11px] text-gray-600 md:inline">{depth?.blurb}</span>
        </label>
        <label className="flex items-center gap-2.5">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-gray-600">Time</span>
          <select
            value={options.time_range}
            onChange={e => set({ time_range: e.target.value as ResearchOptions['time_range'] })}
            className="rounded-full border border-[var(--ws-line)]/[0.08] bg-[var(--ws-surface-0d0e10)] px-3 py-1 text-[12px] text-gray-300 outline-none hover:border-[var(--ws-line)]/20"
          >
            {TIME_RANGES.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select>
        </label>
        <label className={cn('flex cursor-pointer items-center gap-2 text-[12px]', academicForced ? 'text-gray-500' : 'text-gray-300')}
               title="Also search OpenAlex, arXiv and Semantic Scholar for papers">
          <input
            type="checkbox"
            checked={options.academic || academicForced}
            disabled={academicForced}
            onChange={e => set({ academic: e.target.checked })}
            className="h-3.5 w-3.5 accent-[var(--ws-accent)]"
          />
          <BookOpenCheck className="h-3.5 w-3.5 text-[var(--ws-accent-soft)]" />
          Scholarly sources{academicForced && ' (on for papers)'}
        </label>
        <button type="button" onClick={() => setAdvanced(a => !a)}
                className="ml-auto inline-flex items-center gap-1 text-[12px] text-gray-500 hover:text-[var(--ws-ink)]">
          Domains
          <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', advanced && 'rotate-180')} />
        </button>
      </div>
      {advanced && (
        <div className="grid gap-2 sm:grid-cols-2">
          <DomainInput label="Only these sites" placeholder="arxiv.org, nature.com"
                       value={options.include_domains} onChange={v => set({ include_domains: v })} />
          <DomainInput label="Never these sites" placeholder="pinterest.com, quora.com"
                       value={options.exclude_domains} onChange={v => set({ exclude_domains: v })} />
        </div>
      )}
    </div>
  )
}

function DomainInput({ label, placeholder, value, onChange }: {
  label: string; placeholder: string; value: string[]; onChange: (v: string[]) => void
}) {
  const [text, setText] = useState(value.join(', '))
  const commit = (t: string) =>
    onChange(t.split(/[\s,]+/).map(d => d.trim().toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').replace(/\/.*$/, '')).filter(Boolean))
  return (
    <label className="block">
      <span className="mb-1 block font-mono text-[10px] uppercase tracking-[0.14em] text-gray-600">{label}</span>
      <input
        value={text}
        placeholder={placeholder}
        onChange={e => setText(e.target.value)}
        onBlur={e => commit(e.target.value)}
        className="w-full rounded-lg border border-[var(--ws-line)]/[0.08] bg-[var(--ws-surface-0d0e10)] px-3 py-1.5 text-[12.5px] text-gray-200 placeholder-gray-600 outline-none focus:border-[var(--ws-accent)]/40"
      />
    </label>
  )
}
