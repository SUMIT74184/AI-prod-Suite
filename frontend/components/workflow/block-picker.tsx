'use client'

import { useEffect, useMemo, useState } from 'react'
import { Search, X, Zap, Sparkles, Flame, Cog, Plus } from 'lucide-react'
import { cn } from '@/lib/utils'
import { KIND_STYLE, type PickerItem } from '@/lib/workflows/graph'
import { bubbleFill } from './workflow-node'
import BlockIcon from './block-icon'

export type PickerGroup = 'input' | 'process' | 'output'

export interface PickerCategory {
  title: string
  type: PickerGroup
  items: PickerItem[]
}

export type PickerMode =
  | { kind: 'trigger' }
  | { kind: 'any' }
  | { kind: 'after'; label: string }
  | { kind: 'between'; from: string; to: string }

const POPULAR = ['trigger.file_upload', 'ai.prompt:extract_skills', 'ai.prompt:summarize', 'ai.library_prompt', 'ai.prompt:generate_content', 'action.http_request', 'output.display']

// Zapier-style "Add a step" dialog: categories on the left, searchable block grid on the right
export default function BlockPicker({
  mode,
  categories,
  onPick,
  onClose,
}: {
  mode: PickerMode
  categories: PickerCategory[]
  onPick: (item: PickerItem) => void
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const [section, setSection] = useState<string>(mode.kind === 'trigger' ? 'Triggers' : 'Popular')

  // Triggers only start a flow; steps after/between others can't be triggers
  const allowed = useMemo(
    () => categories.filter(c => (mode.kind === 'trigger' ? c.type === 'input' : mode.kind === 'any' ? true : c.type !== 'input')),
    [categories, mode.kind]
  )
  const all = allowed.flatMap(c => c.items)

  const sections = [
    ...(mode.kind === 'trigger' ? [] : [{ title: 'Popular', icon: Flame }]),
    ...allowed.map(c => ({ title: c.title, icon: c.type === 'input' ? Zap : c.type === 'process' ? Sparkles : Cog })),
  ]

  const q = query.trim().toLowerCase()
  const items: PickerItem[] = q
    ? all.filter(i => i.label.toLowerCase().includes(q) || i.hint.toLowerCase().includes(q))
    : section === 'Popular'
      ? POPULAR.map(k => all.find(i => i.key === k)).filter((i): i is PickerItem => !!i)
      : allowed.find(c => c.title === section)?.items || []

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const title = mode.kind === 'trigger' ? 'Choose a trigger' : 'Add a step'
  const subtitle =
    mode.kind === 'trigger'
      ? 'An event that starts your workflow.'
      : mode.kind === 'after'
        ? <>Runs after <span className="text-gray-200">{mode.label}</span></>
        : mode.kind === 'between'
          ? <>Inserted between <span className="text-gray-200">{mode.from}</span> and <span className="text-gray-200">{mode.to}</span></>
          : 'An event your workflow performs.'

  return (
    <div className="absolute inset-0 z-40 flex items-start justify-center bg-black/55 p-6 pt-16 backdrop-blur-[2px] animate-in fade-in duration-150" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-label={title}
        onMouseDown={e => e.stopPropagation()}
        className="flex max-h-[min(560px,100%)] w-full max-w-[720px] flex-col overflow-hidden rounded-2xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)] shadow-[0_40px_120px_-30px_rgba(0,0,0,0.95)] animate-in fade-in zoom-in-95 slide-in-from-top-2 duration-200"
      >
        {/* Header + search */}
        <div className="border-b border-[var(--ws-line)]/[0.07] p-4">
          <div className="mb-3 flex items-start justify-between gap-4">
            <div>
              <h2 className="text-[17px] tracking-tight text-[var(--ws-ink)]">{title}</h2>
              <p className="mt-0.5 text-[12.5px] text-gray-500">{subtitle}</p>
            </div>
            <button onClick={onClose} className="flex h-8 w-8 items-center justify-center rounded-full text-gray-500 transition-colors hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)]" aria-label="Close">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="ws-field flex h-11 items-center gap-2.5 rounded-xl px-3.5">
            <Search className="h-4 w-4 text-gray-500" />
            <input
              autoFocus
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder={mode.kind === 'trigger' ? 'Search triggers…' : 'Search apps and events…'}
              className="flex-1 bg-transparent text-[14px] text-[var(--ws-ink)] placeholder-gray-600 outline-none"
            />
            <kbd className="rounded-md border border-[var(--ws-line)]/10 bg-[var(--ws-overlay)]/[0.04] px-1.5 py-0.5 font-mono text-[10px] text-gray-500">esc</kbd>
          </div>
        </div>

        <div className="flex min-h-0 flex-1">
          {/* Categories */}
          <nav className="w-48 shrink-0 space-y-0.5 overflow-y-auto border-r border-[var(--ws-line)]/[0.07] p-2">
            {sections.map(sec => {
              const active = !q && section === sec.title
              return (
                <button
                  key={sec.title}
                  onClick={() => { setSection(sec.title); setQuery('') }}
                  className={cn(
                    'flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors',
                    active ? 'bg-[var(--ws-overlay)]/[0.07] text-[var(--ws-ink)]' : 'text-gray-400 hover:bg-[var(--ws-overlay)]/[0.04] hover:text-[var(--ws-ink)]'
                  )}
                >
                  <sec.icon className={cn('h-3.5 w-3.5', active ? 'text-[var(--ws-accent-soft)]' : 'text-gray-500')} />
                  {sec.title === 'Processing' ? 'AI & processing' : sec.title}
                </button>
              )
            })}
          </nav>

          {/* Block grid */}
          <div className="min-h-0 flex-1 overflow-y-auto p-3">
            <p className="mb-2 px-1 font-mono text-[10px] uppercase tracking-[0.16em] text-gray-600">
              {q ? `Results for “${query}”` : section === 'Processing' ? 'AI & processing' : section}
            </p>
            {items.length > 0 ? (
              <div className="grid grid-cols-2 gap-2">
                {items.map(item => {
                  const accent = KIND_STYLE[item.kind].accent
                  return (
                    <button
                      key={item.key}
                      onClick={() => item.available && onPick(item)}
                      disabled={!item.available}
                      title={item.available ? undefined : item.unavailableReason ?? 'Not available'}
                      className="group flex items-center gap-3 rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.02] p-2.5 text-left transition-all enabled:hover:border-[var(--ws-accent)]/40 enabled:hover:bg-[var(--ws-overlay)]/[0.04] disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      <span
                        className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-[var(--ws-ink)] transition-transform group-enabled:group-hover:scale-105 [&>svg]:h-[18px] [&>svg]:w-[18px] [&>svg]:stroke-[2]"
                        style={{ background: bubbleFill(accent), color: accent, border: `1px solid color-mix(in srgb, ${accent} 22%, transparent)` }}
                      >
                        <BlockIcon name={item.icon} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-1.5 truncate text-[13.5px] text-gray-100">
                          {item.label}
                          {!item.available && <span className="rounded-full border border-[var(--ws-line)]/10 px-1.5 font-mono text-[9px] uppercase tracking-wider text-gray-500">Off</span>}
                        </span>
                        <span className="block truncate text-[11.5px] text-gray-500">{item.available ? item.hint : item.unavailableReason}</span>
                      </span>
                    </button>
                  )
                })}
              </div>
            ) : (
              <p className="px-1 py-10 text-center text-[13px] text-gray-500">No blocks match “{query}”.</p>
            )}
          </div>
        </div>

        {mode.kind !== 'trigger' && (
          <div className="flex items-center justify-between border-t border-[var(--ws-line)]/[0.07] px-4 py-2.5">
            <span className="text-[12px] text-gray-600">Can’t find it? Write your own instructions for the model.</span>
            <button
              onClick={() => {
                const custom = all.find(i => i.blockType === 'ai.prompt' && !i.preset)
                if (custom) onPick(custom)
              }}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--ws-line)]/[0.12] px-3 py-1 text-[12.5px] text-gray-300 transition-colors hover:border-[var(--ws-line)]/30 hover:text-[var(--ws-ink)]"
            >
              <Plus className="h-3.5 w-3.5" /> Custom AI step
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
