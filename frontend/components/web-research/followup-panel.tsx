'use client'

import { useState } from 'react'
import { ArrowRight, Globe, Loader2, MessageSquarePlus } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Markdown } from '@/components/workspace/markdown'
import { MonoLabel } from '@/components/workspace/kit'
import { linkCitations, type FollowupTurn, type SourceCard } from '@/lib/web-research'

/** Ask follow-up questions answered from the report's sources (optionally searching the web again). */
export function FollowupPanel({ turns, suggestions, sources, busy, onAsk }: {
  turns: FollowupTurn[]
  suggestions: string[]
  sources: SourceCard[]
  busy: boolean
  onAsk: (question: string, searchWeb: boolean) => void
}) {
  const [text, setText] = useState('')
  const [searchWeb, setSearchWeb] = useState(false)
  const asked = new Set(turns.map(t => t.question))
  const open = suggestions.filter(s => !asked.has(s))

  const submit = (q: string) => {
    const question = q.trim()
    if (!question || busy) return
    onAsk(question, searchWeb)
    setText('')
  }

  return (
    <section className="mt-14 border-t border-[var(--ws-line)]/[0.07] pt-8">
      <MonoLabel index="?">Ask a follow-up</MonoLabel>
      <p className="mt-2 text-[13px] text-gray-500">
        Answers come from the sources above and cite them. Turn on web search to look for new sources.
      </p>

      {turns.length > 0 && (
        <ol className="mt-6 space-y-6">
          {turns.map((t, i) => (
            <li key={i} className="space-y-3">
              <p className="flex items-start gap-2 text-[15px] text-[var(--ws-ink)]">
                <MessageSquarePlus className="mt-1 h-4 w-4 shrink-0 text-[var(--ws-accent-soft)]" />
                {t.question}
                {t.searched_web && <span className="ml-1 mt-1 inline-flex shrink-0 items-center gap-1 rounded-full border border-[var(--ws-line)]/10 px-1.5 py-px font-mono text-[9.5px] uppercase tracking-wider text-gray-500"><Globe className="h-2.5 w-2.5" /> web</span>}
              </p>
              <div className="rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] px-4 py-3">
                {t.pending ? (
                  <p className="flex items-center gap-2 text-[13px] text-gray-500"><Loader2 className="h-3.5 w-3.5 animate-spin" /> {t.searched_web ? 'Searching and reading new sources…' : 'Reading the sources…'}</p>
                ) : t.error ? (
                  <p className="text-[13px] text-red-300">{t.error}</p>
                ) : (
                  <>
                    <Markdown content={linkCitations(t.answer || '', sources)} />
                    {t.new_sources && t.new_sources.length > 0 && (
                      <p className="mt-1 font-mono text-[10.5px] text-gray-500">
                        New sources: {t.new_sources.map(s => `${s.id} ${s.site}`).join(' · ')}
                      </p>
                    )}
                  </>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}

      {open.length > 0 && (
        <div className="mt-6 flex flex-wrap gap-2">
          {open.map(s => (
            <button key={s} type="button" disabled={busy} onClick={() => submit(s)}
                    className="rounded-full border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.02] px-3 py-1.5 text-left text-[12.5px] text-gray-300 transition-colors hover:border-[var(--ws-accent)]/40 hover:text-[var(--ws-ink)] disabled:opacity-50">
              {s}
            </button>
          ))}
        </div>
      )}

      <div className="ws-field mt-4 rounded-xl p-1.5">
        <div className="flex items-end gap-2">
          <textarea
            value={text}
            onChange={e => setText(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(text) } }}
            rows={2}
            placeholder="Ask about anything in the report…"
            className="min-h-[44px] flex-1 resize-none bg-transparent px-2 py-1 text-[14px] leading-snug text-[var(--ws-ink)] placeholder-gray-600 outline-none"
          />
          <button type="button" onClick={() => submit(text)} disabled={busy || !text.trim()}
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[var(--ws-button)] text-[var(--ws-button-foreground)] transition-colors hover:bg-[var(--ws-accent-soft)] disabled:bg-[var(--ws-overlay)]/[0.06] disabled:text-gray-500">
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ArrowRight className="h-3.5 w-3.5" />}
          </button>
        </div>
        <label className={cn('flex cursor-pointer items-center gap-2 px-2 pb-1 pt-1.5 text-[12px]', searchWeb ? 'text-gray-200' : 'text-gray-500')}>
          <input type="checkbox" checked={searchWeb} onChange={e => setSearchWeb(e.target.checked)} className="h-3.5 w-3.5 accent-[var(--ws-accent)]" />
          <Globe className="h-3.5 w-3.5" /> Also search the web for new sources
        </label>
      </div>
    </section>
  )
}
