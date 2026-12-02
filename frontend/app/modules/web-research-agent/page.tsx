'use client'

import { useState, useRef, useEffect, Suspense } from 'react'
import { Loader2, Download, AlertCircle, AlertTriangle, Globe, Search, BookOpen, Brain, FileText, ArrowRight, ArrowUpRight, Check, ChevronRight, Copy, Plus, RotateCw, Quote, type LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useSearchParams, useRouter } from 'next/navigation'
import { Markdown, extractHeadings } from '@/components/workspace/markdown'
import { ModuleHeader, MonoLabel, StatusDot, Kbd, ui } from '@/components/workspace/kit'
import { SegmentTabs } from '@/components/workspace/review-report'
import { apiFetch } from '@/lib/api'
import { ModePicker, OptionsBar, MODE_ICONS } from '@/components/web-research/research-options'
import { SourcesPanel, KindBadge } from '@/components/web-research/sources-panel'
import { FollowupPanel } from '@/components/web-research/followup-panel'
import {
  DEFAULT_OPTIONS, MODES, TIME_RANGES, DEPTHS, download, hostOf, linkCitations, normaliseResult, normaliseSources,
  parseHistory, slugFile, toBibtex,
  type FollowupTurn, type ResearchMode, type ResearchOptions, type ResearchResult, type SourceCard,
} from '@/lib/web-research'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

type NodeStatus = 'pending' | 'active' | 'done' | 'error'
type StepId = 'plan' | 'search' | 'read' | 'analyze' | 'write_report'

interface AgentStep {
  id: StepId
  label: string
  icon: React.ReactNode
  status: NodeStatus
  message: string
}

interface Capabilities { providers: string[]; reliable_search: boolean }

const INITIAL_STEPS: AgentStep[] = [
  { id: 'plan',         label: 'Plan',         icon: <Brain className="w-4 h-4" />,    status: 'pending', message: 'Waiting' },
  { id: 'search',       label: 'Search',       icon: <Search className="w-4 h-4" />,   status: 'pending', message: 'Waiting' },
  { id: 'read',         label: 'Read sources', icon: <BookOpen className="w-4 h-4" />, status: 'pending', message: 'Waiting' },
  { id: 'analyze',      label: 'Analyze',      icon: <Brain className="w-4 h-4" />,    status: 'pending', message: 'Waiting' },
  { id: 'write_report', label: 'Write report', icon: <FileText className="w-4 h-4" />, status: 'pending', message: 'Waiting' },
]
const STEP_ORDER: StepId[] = INITIAL_STEPS.map(s => s.id)

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

function WebResearchAgentContent() {
  const searchParams = useSearchParams()
  const router = useRouter()
  const sessionId = searchParams.get('sessionId')

  const [query, setQuery] = useState('')
  const [options, setOptions] = useState<ResearchOptions>(DEFAULT_OPTIONS)
  const [isResearching, setIsResearching] = useState(false)
  const [steps, setSteps] = useState<AgentStep[]>(INITIAL_STEPS)
  const [result, setResult] = useState<ResearchResult | null>(null)
  const [runId, setRunId] = useState<string | undefined>()
  const [modeLabel, setModeLabel] = useState('')
  const [subQueries, setSubQueries] = useState<string[]>([])
  const [gapQueries, setGapQueries] = useState<string[]>([])
  const [liveSources, setLiveSources] = useState<SourceCard[]>([])
  const [warnings, setWarnings] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [streamLog, setStreamLog] = useState<string[]>([])
  const [liveInsights, setLiveInsights] = useState<{
    topResults?: Array<{ title: string; url: string; snippet: string; kind?: string }>
    synthesis?: string
    gaps?: string[]
    confidence?: string
  }>({})
  const [followups, setFollowups] = useState<FollowupTurn[]>([])
  const [followupBusy, setFollowupBusy] = useState(false)
  const [caps, setCaps] = useState<Capabilities | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const startedSessionRef = useRef<string | null>(null)

  const [view, setView] = useState<'report' | 'sources' | 'activity'>('report')
  const [copied, setCopied] = useState(false)

  // ---------------------------------------------------------------------------
  // Capabilities (which search engines are configured)
  // ---------------------------------------------------------------------------

  useEffect(() => {
    apiFetch('/api/py/web-research/capabilities')
      .then(r => (r.ok ? r.json() : null))
      .then(d => d && setCaps(d))
      .catch(() => {})
  }, [])

  // ---------------------------------------------------------------------------
  // Load session history
  // ---------------------------------------------------------------------------

  useEffect(() => {
    if (!sessionId) {
      resetState()
      setQuery('')
      return
    }
    if (startedSessionRef.current === sessionId) return   // the run we just started; nothing saved yet
    let cancelled = false
    ;(async () => {
      try {
        const res = await apiFetch(`/api/py/conversations/${sessionId}`)
        if (!res.ok || cancelled) return
        const data = await res.json()
        if (!data.messages || data.messages.length < 2) return
        const { query: q, result: r, followups: f } = parseHistory(data.messages)
        if (cancelled) return
        resetState()
        setQuery(q)
        if (r) {
          setResult(r)
          setRunId(r.run_id)
          setSubQueries(r.sub_queries)
          setModeLabel(r.mode_label || '')
          setWarnings(r.warnings)
          if (r.options) setOptions({ ...DEFAULT_OPTIONS, ...r.options } as ResearchOptions)
        }
        setFollowups(f)
        setSteps(INITIAL_STEPS.map(s => ({ ...s, status: 'done' as const, message: 'Loaded from history' })))
      } catch (err) {
        console.error('Failed to load session', err)
      }
    })()
    return () => { cancelled = true }
  }, [sessionId])

  // ---------------------------------------------------------------------------
  // Helpers
  // ---------------------------------------------------------------------------

  const resetState = () => {
    setSteps(INITIAL_STEPS.map(s => ({ ...s, status: 'pending', message: 'Waiting' })))
    setResult(null)
    setRunId(undefined)
    setModeLabel('')
    setSubQueries([])
    setGapQueries([])
    setLiveSources([])
    setWarnings([])
    setDraft('')
    setStreamLog([])
    setLiveInsights({})
    setFollowups([])
    setView('report')
  }

  /** Make one step active: earlier steps done, later steps waiting (they re-run in a new round). */
  const activate = (stepId: StepId, message: string) => {
    const at = STEP_ORDER.indexOf(stepId)
    setSteps(prev => prev.map((s, i) => {
      if (i === at) return { ...s, status: 'active', message }
      if (i < at && s.status !== 'done') return { ...s, status: 'done', message: s.status === 'active' ? 'Complete' : s.message }
      if (i > at && s.status !== 'pending') return { ...s, status: 'pending', message: 'Next round' }
      return s
    }))
  }
  const finish = (stepId: StepId, message: string) =>
    setSteps(prev => prev.map(s => (s.id === stepId ? { ...s, status: 'done', message } : s)))

  // ---------------------------------------------------------------------------
  // Research — one SSE stream runs the agent; the final event carries the result
  // ---------------------------------------------------------------------------

  const handleResearch = async () => {
    if (!query.trim() || isResearching) return

    resetState()
    setIsResearching(true)
    activate('plan', 'Choosing format and search angles…')
    abortRef.current = new AbortController()

    const currentSessionId = crypto.randomUUID()
    startedSessionRef.current = currentSessionId
    router.push(`/modules/web-research-agent?sessionId=${currentSessionId}`)

    const params = new URLSearchParams({
      query,
      session_id: currentSessionId,
      mode: options.mode,
      depth: options.depth,
      time_range: options.time_range,
      include_domains: options.include_domains.join(','),
      exclude_domains: options.exclude_domains.join(','),
      academic: String(options.academic),
    })

    try {
      const response = await apiFetch(`/api/py/web-research/stream?${params}`, {
        headers: { Accept: 'text/event-stream' },
        signal: abortRef.current.signal,
      })
      if (!response.ok) {
        const detail = await response.json().catch(() => null)
        throw new Error(detail?.detail || `Stream failed: ${response.statusText}`)
      }

      const reader = response.body!.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          const jsonStr = line.slice(6).trim()
          if (!jsonStr) continue
          let event: { status: string; message: string; data: any }
          try {
            event = JSON.parse(jsonStr)
          } catch {
            continue
          }
          handleEvent(event)
        }
      }
    } catch (err: any) {
      if (err?.name === 'AbortError') return
      console.error('Research failed:', err)
      setSteps(prev => prev.map(s => (s.status === 'active' ? { ...s, status: 'error' as const, message: 'Failed' } : s)))
      setWarnings(prev => [...prev, err?.message || 'Research failed'])
    } finally {
      setIsResearching(false)
    }
  }

  const handleEvent = ({ status, message, data }: { status: string; message: string; data: any }) => {
    if (status !== 'report_delta' && status !== 'progress') setStreamLog(prev => [...prev, `[${status}] ${message}`])
    if (data?.warnings) setWarnings(data.warnings)

    switch (status) {
      case 'start':
        setRunId(data.run_id)
        break

      case 'plan':
        finish('plan', `${data.mode_label} · ${data.sub_queries?.length ?? 0} angles`)
        setModeLabel(data.mode_label || '')
        setSubQueries(data.sub_queries ?? [])
        activate('search', 'Searching in parallel…')
        break

      case 'progress': {
        const stage = data.stage as StepId
        if (STEP_ORDER.includes(stage)) {
          setSteps(prev => prev.map(s => (s.id === stage ? { ...s, status: 'active', message } : s)))
        }
        if (stage === 'read') setStreamLog(prev => (data.page ? [...prev, `[read] ${message}`] : prev))
        break
      }

      case 'search':
        finish('search', `Round ${data.iteration}: ${data.result_count} results${data.papers ? ` · ${data.papers} papers` : ''}`)
        setLiveInsights(prev => ({ ...prev, topResults: data.top_results }))
        activate('read', 'Choosing pages across all angles…')
        break

      case 'read':
        finish('read', `${data.new_sources?.length ?? 0} new · ${data.sources?.length ?? 0} total`)
        setLiveSources(normaliseSources(data.sources))
        activate('analyze', 'Weighing the evidence…')
        break

      case 'analyze':
        finish('analyze', data.needs_more ? 'Gaps found' : `Confidence: ${data.confidence || '—'}`)
        setLiveInsights(prev => ({ ...prev, synthesis: data.synthesis, gaps: data.gaps, confidence: data.confidence }))
        if (data.needs_more) {
          setGapQueries(prev => [...prev, ...(data.follow_up_queries ?? [])])
          activate('search', 'Filling gaps with new searches…')
        } else {
          activate('write_report', 'Writing…')
        }
        break

      case 'report_delta':
        setDraft(prev => prev + (data.text ?? ''))
        break

      case 'write_report':
        finish('write_report', `${data.sections?.length ?? 0} sections · ${data.cited ?? 0} sources cited`)
        break

      case 'complete': {
        const r = normaliseResult(data)
        setSteps(prev => prev.map(s => ({ ...s, status: s.status === 'error' ? s.status : 'done' as const })))
        setResult(r)
        setRunId(r.run_id)
        setSubQueries(r.sub_queries)
        setWarnings(r.warnings)
        setDraft('')
        window.dispatchEvent(new Event('refresh-conversations'))
        break
      }

      case 'error':
        setSteps(prev => prev.map(s =>
          s.status === 'active' || s.status === 'pending' ? { ...s, status: 'error' as const, message: data?.message || message || 'Failed' } : s))
        setWarnings(prev => [...prev, message])
        break
    }
  }

  // ---------------------------------------------------------------------------
  // Follow-up questions
  // ---------------------------------------------------------------------------

  const handleFollowup = async (question: string, searchWeb: boolean) => {
    setFollowupBusy(true)
    setFollowups(prev => [...prev, { question, pending: true, searched_web: searchWeb }])
    const update = (patch: Partial<FollowupTurn>) =>
      setFollowups(prev => prev.map((t, i) => (i === prev.length - 1 ? { ...t, ...patch, pending: false } : t)))
    try {
      const res = await apiFetch('/api/py/web-research/followup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, session_id: sessionId, run_id: runId, search_web: searchWeb }),
      })
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(body?.detail || `Request failed (${res.status})`)
      const newSources = normaliseSources(body.new_sources)
      update({ answer: body.answer, new_sources: newSources, searched_web: body.searched_web })
      if (newSources.length) setResult(prev => (prev ? { ...prev, sources: [...prev.sources, ...newSources] } : prev))
    } catch (err: any) {
      update({ error: err?.message || 'Could not answer' })
    } finally {
      setFollowupBusy(false)
    }
  }

  // ---------------------------------------------------------------------------
  // Export
  // ---------------------------------------------------------------------------

  const fullMarkdown = () => {
    if (!result) return ''
    const thread = followups.filter(t => t.answer)
    if (!thread.length) return result.report
    return `${result.report}\n\n## Follow-up questions\n\n${thread.map(t => `### ${t.question}\n\n${t.answer}`).join('\n\n')}\n`
  }

  const handleExport = () => result && download(`${slugFile(result.title || query)}.md`, fullMarkdown())
  const handleBibtex = () => result && download(`${slugFile(result.title || query)}.bib`, toBibtex(result.sources), 'application/x-bibtex')
  const handleCopyReport = () => {
    if (!result) return
    navigator.clipboard.writeText(fullMarkdown())
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const handleComposerKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleResearch()
    }
  }

  // ---------------------------------------------------------------------------
  // Render
  // ---------------------------------------------------------------------------

  const inStudio = isResearching || !!result
  const sources = result?.sources ?? liveSources
  const reportMd = result?.report ? linkCitations(result.report, result.sources) : ''
  const headings = result?.report ? extractHeadings(result.report).filter(h => h.level > 1) : []
  const cited = new Set((result?.report.match(/\[S\d+\]/g) ?? []).map(c => c.slice(1, -1)))
  const searchDone = steps.find(s => s.id === 'search')?.status === 'done'
  const stats = result?.stats
  const ModeIcon = MODE_ICONS[(result?.mode as ResearchMode) || options.mode] ?? MODE_ICONS.auto

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--ws-surface-0a0a0a)]">
      <ModuleHeader
        index="M.04"
        section="Research"
        title="Web Research"
        accent="Agent"
        description="LangGraph agent · plan → search → read → analyze ⟲ → structured, cited report"
        actions={inStudio && !isResearching && (
          <button onClick={() => router.push('/modules/web-research-agent')} className={ui.btnOutline}>
            <Plus className="h-3.5 w-3.5" />
            New research
          </button>
        )}
      />

      {!inStudio ? (
        /* ─── Start page ─── */
        <div className="relative min-h-0 flex-1 overflow-y-auto">
          <div className="lab-grid-bg lab-grid-fade pointer-events-none absolute inset-0 opacity-70" />
          <div className="lab-aurora pointer-events-none absolute left-1/2 top-10 h-[320px] w-[720px] rounded-full bg-[radial-gradient(closest-side,rgba(var(--ws-accent-rgb),0.14),rgba(124,58,237,0.08),transparent)] blur-2xl" />

          <div className="relative mx-auto max-w-3xl px-6 pb-16 pt-12">
            <div className="lab-enter">
              <MonoLabel index="◆">Deep research</MonoLabel>
              <h2 className="mt-4 text-[40px] leading-[1.05] tracking-[-0.035em] text-[var(--ws-ink)]">
                What should the agents <span className="text-[var(--ws-accent-soft)]">look into?</span>
              </h2>
              <p className="mt-4 max-w-xl text-[15px] leading-relaxed text-gray-400">
                Ask a question, paste a paper link, or name things to compare. The agent searches the web and scholarly
                indexes, reads the sources, and writes a structured report where every claim links to its source.
              </p>
            </div>

            {/* Composer */}
            <div className="lab-enter ws-field mt-8 rounded-2xl p-2 shadow-[0_30px_80px_-40px_rgba(var(--ws-accent-rgb),0.45)]" style={{ animationDelay: '100ms' }}>
              <textarea
                value={query}
                onChange={e => setQuery(e.target.value)}
                onKeyDown={handleComposerKey}
                rows={3}
                autoFocus
                placeholder={PLACEHOLDERS[options.mode]}
                className="w-full resize-none bg-transparent px-3 pt-2 text-[16px] leading-relaxed text-[var(--ws-ink)] placeholder-gray-600 outline-none"
              />
              <div className="flex items-center justify-between gap-3 border-t border-[var(--ws-line)]/[0.06] px-2 pt-2">
                <span className="flex items-center gap-2 font-mono text-[10.5px] uppercase tracking-[0.14em] text-gray-600">
                  <ModeIcon className="h-3.5 w-3.5 text-[var(--ws-accent-soft)]" />
                  {MODES.find(m => m.id === options.mode)?.label} · {options.depth}
                </span>
                <div className="flex items-center gap-2.5">
                  <span className="hidden text-[11px] text-gray-600 sm:inline"><Kbd>↵</Kbd> run · <Kbd>⇧↵</Kbd> newline</span>
                  <button onClick={handleResearch} disabled={!query.trim()} className={cn(ui.btnPrimary, 'h-9')}>
                    Research
                    <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
                  </button>
                </div>
              </div>
            </div>

            {/* Format + options */}
            <div className="lab-enter mt-6 space-y-4" style={{ animationDelay: '150ms' }}>
              <MonoLabel index="01">Report format</MonoLabel>
              <ModePicker value={options.mode} onChange={mode => setOptions(o => ({ ...o, mode }))} />
              <OptionsBar options={options} onChange={setOptions} />
              {caps && !caps.reliable_search && (
                <p className="flex items-start gap-2 rounded-lg border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.02] px-3 py-2 text-[12px] text-gray-500">
                  <Globe className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gray-600" />
                  Using free web search ({caps.providers.join(' → ') || 'none available'}), which can be slow or rate-limited.
                  Add TAVILY_API_KEY or BRAVE_API_KEY to backend/.env for faster, more reliable results.
                </p>
              )}
            </div>

            {/* Suggestions */}
            <div className="lab-enter mt-8 grid gap-2 sm:grid-cols-2" style={{ animationDelay: '200ms' }}>
              {SUGGESTIONS.map(s => {
                const Icon = MODE_ICONS[s.mode]
                return (
                  <button
                    key={s.q}
                    onClick={() => { setQuery(s.q); setOptions(o => ({ ...o, mode: s.mode })) }}
                    className="group flex flex-col gap-2 rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] p-3.5 text-left transition-all hover:border-[var(--ws-accent)]/35 hover:bg-[var(--ws-accent)]/[0.04]"
                  >
                    <span className="flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.14em] text-gray-600">
                      <span className="flex items-center gap-1.5"><Icon className="h-3 w-3" />{s.tag}</span>
                      <ArrowUpRight className="h-3 w-3 opacity-0 transition-opacity group-hover:opacity-100" />
                    </span>
                    <span className="text-[13.5px] leading-snug text-gray-300 group-hover:text-[var(--ws-ink)]">{s.q}</span>
                  </button>
                )
              })}
            </div>

            {/* How it works */}
            <div className="lab-enter mt-14" style={{ animationDelay: '300ms' }}>
              <MonoLabel index="02" className="mb-5">How the agent works</MonoLabel>
              <GraphFlow />
            </div>
          </div>
        </div>
      ) : (
        /* ─── Studio ─── */
        <div className="flex min-h-0 flex-1 gap-3 p-3">
          {/* LEFT: run panel */}
          <aside className="flex w-[340px] shrink-0 flex-col overflow-hidden rounded-2xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-surface-070708)]">
            <div className="border-b border-[var(--ws-line)]/[0.06] p-4">
              <MonoLabel index="01" className="mb-2.5">Question</MonoLabel>
              <div className="ws-field flex items-start gap-2 rounded-xl p-1.5">
                <textarea
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  onKeyDown={handleComposerKey}
                  disabled={isResearching}
                  rows={2}
                  className="min-h-[44px] flex-1 resize-none bg-transparent px-2 py-1 text-[14px] leading-snug text-[var(--ws-ink)] outline-none disabled:opacity-70"
                />
                <button
                  onClick={handleResearch}
                  disabled={isResearching || !query.trim()}
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[var(--ws-button)] text-[var(--ws-button-foreground)] transition-colors hover:bg-[var(--ws-accent-soft)] disabled:bg-[var(--ws-overlay)]/[0.06] disabled:text-gray-500"
                  title="Run again with these settings"
                >
                  {isResearching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCw className="h-3.5 w-3.5" />}
                </button>
              </div>
              <div className="mt-2.5 flex flex-wrap gap-1">
                <span className={ui.chip}><ModeIcon className="h-3 w-3 text-[var(--ws-accent-soft)]" />{modeLabel || MODES.find(m => m.id === options.mode)?.label}</span>
                <span className={ui.chip}>{DEPTHS.find(d => d.id === options.depth)?.label}</span>
                {options.time_range !== 'any' && <span className={ui.chip}>{TIME_RANGES.find(t => t.id === options.time_range)?.label}</span>}
                {options.include_domains.length > 0 && <span className={ui.chip} title={options.include_domains.join(', ')}>{options.include_domains.length} sites only</span>}
              </div>
            </div>

            <div className="min-h-0 flex-1 space-y-7 overflow-y-auto p-4">
              {/* Agent trace */}
              <div>
                <div className="mb-4 flex items-center justify-between">
                  <MonoLabel index="02">Agent graph</MonoLabel>
                  {result && result.iteration > 1 && <span className={ui.chip}>{result.iteration} rounds</span>}
                </div>
                <ol>
                  {steps.map((step, idx) => (
                    <li key={step.id} className="relative flex gap-3 pb-4 last:pb-0">
                      {idx < steps.length - 1 && (
                        <span className={cn(
                          'absolute left-[13px] top-7 h-[calc(100%-24px)] w-px',
                          step.status === 'done' ? 'bg-gradient-to-b from-emerald-400/50 to-[var(--ws-line)]/10' : 'bg-[var(--ws-overlay)]/[0.07]'
                        )} />
                      )}
                      <span className={cn(
                        'relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border transition-all duration-500',
                        step.status === 'pending' && 'border-[var(--ws-line)]/10 bg-[var(--ws-surface-0d0e10)] text-gray-600',
                        step.status === 'active' && 'border-[var(--ws-accent)]/60 bg-[var(--ws-surface-1a120b)] text-[var(--ws-accent-soft)] shadow-[0_0_20px_rgba(var(--ws-accent-rgb),0.35)]',
                        step.status === 'done' && 'border-emerald-400/30 bg-emerald-500/10 text-emerald-300',
                        step.status === 'error' && 'border-red-400/40 bg-red-500/10 text-red-300',
                      )}>
                        {step.status === 'active' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> :
                          step.status === 'done' ? <Check className="h-3.5 w-3.5" /> :
                          step.status === 'error' ? <AlertCircle className="h-3.5 w-3.5" /> :
                          <span className="[&>svg]:h-3.5 [&>svg]:w-3.5">{step.icon}</span>}
                      </span>
                      <div className="min-w-0 flex-1 pt-0.5">
                        <p className={cn('text-[13px]', step.status === 'pending' ? 'text-gray-500' : 'text-[var(--ws-ink)]')}>{step.label}</p>
                        <p className={cn('mt-0.5 truncate font-mono text-[10.5px]', step.status === 'active' ? 'text-[var(--ws-accent-soft)]' : 'text-gray-600')} title={step.message}>{step.message}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              </div>

              {/* Search angles */}
              {subQueries.length > 0 && (
                <div>
                  <MonoLabel index="03" className="mb-3">Search angles · {subQueries.length + gapQueries.length}</MonoLabel>
                  <ol className="space-y-1">
                    {subQueries.map((q, i) => <QueryRow key={`q${i}`} text={q} done={searchDone} delay={i * 80} />)}
                    {gapQueries.map((q, i) => <QueryRow key={`g${i}`} text={q} done={searchDone} delay={i * 80} gap />)}
                  </ol>
                </div>
              )}

              {/* Sources */}
              {sources.length > 0 && (
                <div>
                  <MonoLabel index="04" className="mb-3">Sources read · {sources.length}</MonoLabel>
                  <div className="space-y-1">
                    {sources.slice(0, 14).map(s => (
                      <a
                        key={s.id}
                        href={s.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={s.title}
                        className="group flex items-center gap-2.5 rounded-lg border border-transparent px-2 py-1.5 transition-colors hover:border-[var(--ws-line)]/[0.07] hover:bg-[var(--ws-overlay)]/[0.03] animate-in fade-in"
                      >
                        <SourceAvatar host={s.site || hostOf(s.url)} />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[12.5px] text-gray-200">{s.title}</p>
                          <p className="flex items-center gap-1.5 truncate font-mono text-[10px] text-gray-600">{s.site}{s.kind !== 'web' && <KindBadge kind={s.kind} />}</p>
                        </div>
                        <span className="font-mono text-[10px] text-gray-600 group-hover:hidden">{s.id}</span>
                        <ArrowUpRight className="hidden h-3 w-3 text-gray-400 group-hover:block" />
                      </a>
                    ))}
                    {sources.length > 14 && result && (
                      <button onClick={() => setView('sources')} className="px-2 pt-1 text-[12px] text-gray-500 hover:text-[var(--ws-ink)]">
                        + {sources.length - 14} more
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>
          </aside>

          {/* RIGHT: report / live notebook */}
          <section className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-2xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-surface-0b0b0c)]">
            <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-[var(--ws-line)]/[0.06] px-4">
              {result?.report ? (
                <SegmentTabs
                  value={view}
                  onChange={setView}
                  tabs={[
                    { id: 'report', label: 'Report' },
                    { id: 'sources', label: `Sources ${result.sources.length}` },
                    { id: 'activity', label: `Activity ${streamLog.length || ''}`.trim() },
                  ]}
                />
              ) : (
                <span className="flex items-center gap-2.5 font-mono text-[10.5px] uppercase tracking-[0.16em] text-gray-400">
                  <StatusDot tone="live" /> Live notebook
                </span>
              )}
              {result?.report && (
                <div className="flex items-center gap-1">
                  <button onClick={handleCopyReport} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 font-mono text-[10.5px] uppercase tracking-wider text-gray-500 transition-colors hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)]">
                    {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                    {copied ? 'Copied' : 'Copy'}
                  </button>
                  <button onClick={handleBibtex} disabled={!result.sources.length} title="Citations for Zotero, Mendeley, LaTeX"
                          className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 font-mono text-[10.5px] uppercase tracking-wider text-gray-500 transition-colors hover:bg-[var(--ws-overlay)]/[0.06] hover:text-[var(--ws-ink)] disabled:opacity-40">
                    <Quote className="h-3 w-3" />
                    .bib
                  </button>
                  <button onClick={handleExport} className={cn(ui.btnOutline, 'py-1')}>
                    <Download className="h-3.5 w-3.5" />
                    Export .md
                  </button>
                </div>
              )}
            </div>

            <div className="relative min-h-0 flex-1 overflow-y-auto">
              {/* Live notebook while running */}
              {isResearching && !result && (
                <div className="mx-auto max-w-2xl px-6 py-8">
                  <p className="mb-8 text-[22px] leading-snug tracking-[-0.02em] text-[var(--ws-ink)]">
                    Researching <span className="text-[var(--ws-accent-soft)]">“{query}”</span>
                  </p>

                  <WarningList warnings={warnings} />

                  <ol className="relative space-y-4 border-l border-[var(--ws-line)]/[0.07] pl-6">
                    <NotebookEntry icon={Brain} label="Plan" done={subQueries.length > 0} waiting="Choosing a report format and search angles…">
                      {subQueries.length > 0 && <p className="text-[13.5px] text-gray-300">{modeLabel} · {subQueries.length} search angles — see the left panel.</p>}
                    </NotebookEntry>

                    {(liveInsights.topResults?.length || steps.find(s => s.id === 'search')?.status === 'active') && (
                      <NotebookEntry icon={Search} label="Latest search findings" done={!!liveInsights.topResults?.length} waiting="Searching the web…">
                        {liveInsights.topResults && (
                          <div className="space-y-2.5">
                            {liveInsights.topResults.slice(0, 4).map((res, i) => (
                              <div key={i} className="rounded-lg border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.02] px-3 py-2">
                                <p className="flex items-center gap-2 truncate text-[13px] text-gray-200">{res.kind && res.kind !== 'web' && <KindBadge kind={res.kind} />}{res.title}</p>
                                <p className="mt-0.5 truncate font-mono text-[10.5px] text-gray-600">{res.url}</p>
                              </div>
                            ))}
                          </div>
                        )}
                      </NotebookEntry>
                    )}

                    {(liveSources.length > 0 || steps.find(s => s.id === 'read')?.status === 'active') && (
                      <NotebookEntry icon={BookOpen} label="Reading sources" done={liveSources.length > 0 && steps.find(s => s.id === 'read')?.status !== 'active'}
                                     waiting={steps.find(s => s.id === 'read')?.message}>
                        {liveSources.length > 0 && (
                          <div className="space-y-1.5">
                            {liveSources.map(s => (
                              <div key={s.id} className="flex items-center justify-between gap-4">
                                <p className="flex min-w-0 items-center gap-2 text-[13px] text-gray-300">
                                  <span className="font-mono text-[10.5px] text-[var(--ws-accent-soft)]">{s.id}</span>
                                  <span className="truncate">{s.title}</span>
                                </p>
                                <span className="shrink-0 font-mono text-[10.5px] text-gray-500">{s.abstract_only ? 'abstract' : `${s.word_count ?? 0} words`}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </NotebookEntry>
                    )}

                    {liveInsights.synthesis && (
                      <NotebookEntry
                        icon={Brain}
                        label="Live synthesis"
                        done
                        badge={liveInsights.confidence && (
                          <span className={cn(
                            'rounded-full border px-2 py-0.5 font-mono text-[9.5px] uppercase tracking-wider',
                            liveInsights.confidence === 'high' ? 'border-emerald-400/25 bg-emerald-500/10 text-emerald-300'
                              : liveInsights.confidence === 'medium' ? 'border-sky-400/25 bg-sky-500/10 text-sky-300'
                              : 'border-amber-400/25 bg-amber-500/10 text-amber-300'
                          )}>
                            {liveInsights.confidence} confidence
                          </span>
                        )}
                      >
                        <Markdown content={linkCitations(liveInsights.synthesis, liveSources)} />
                        {!!liveInsights.gaps?.length && (
                          <div className="mt-1 border-t border-[var(--ws-line)]/[0.06] pt-3 text-[13px] text-gray-400">
                            <span className="mr-2 font-mono text-[10px] uppercase tracking-[0.14em] text-gray-500">Gaps</span>
                            {liveInsights.gaps.join(' · ')}
                          </div>
                        )}
                      </NotebookEntry>
                    )}

                    {draft && (
                      <NotebookEntry icon={FileText} label="Writing report — live draft" done={false} waiting="">
                        <div className="max-h-[60vh] overflow-hidden [mask-image:linear-gradient(0deg,transparent,#000_25%)]">
                          <Markdown content={linkCitations(draft, liveSources)} />
                        </div>
                      </NotebookEntry>
                    )}
                  </ol>

                  <div className="mt-8 rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-surface-0c0d0f)] px-4 py-3 font-mono text-[11.5px] text-gray-500">
                    <span className="text-[var(--ws-accent-soft)]">❯</span> {steps.find(s => s.status === 'active')?.message || streamLog[streamLog.length - 1] || 'Initializing...'}
                    <span className="lab-caret ml-1 text-gray-400">▍</span>
                  </div>
                </div>
              )}

              {/* Final report */}
              {result?.report && view === 'report' && (
                <div className="mx-auto flex max-w-[1080px] gap-10 px-6 py-10">
                  <article className="min-w-0 max-w-[740px] flex-1">
                    <div className="mb-8 border-b border-[var(--ws-line)]/[0.06] pb-6">
                      <MonoLabel index="◆">{result.mode_label || 'Research report'}</MonoLabel>
                      <p className="mt-3 text-[13px] text-gray-500">
                        Answering <span className="text-[15px] text-gray-300">“{query}”</span>
                      </p>
                      <div className="mt-4 flex flex-wrap gap-1.5">
                        <button onClick={() => setView('sources')} className={cn(ui.chip, 'hover:text-[var(--ws-ink)]')}>
                          <Globe className="h-3 w-3 text-[var(--ws-accent-soft)]" />{result.sources.length} sources read{cited.size ? ` · ${cited.size} cited` : ''}
                        </button>
                        {stats?.words_read ? <span className={ui.chip}>{Math.round(stats.words_read / 1000)}k words analysed</span> : null}
                        {result.iteration > 0 && <span className={ui.chip}>{result.iteration} search round{result.iteration !== 1 ? 's' : ''}</span>}
                        {result.analysis?.confidence && <span className={ui.chip}>{result.analysis.confidence} confidence</span>}
                        {stats?.elapsed ? <span className={ui.chip}>{Math.round(stats.elapsed)}s</span> : null}
                      </div>
                    </div>

                    <WarningList warnings={warnings} />
                    <Markdown content={reportMd} />

                    <FollowupPanel
                      turns={followups}
                      suggestions={result.suggested_questions}
                      sources={result.sources}
                      busy={followupBusy}
                      onAsk={handleFollowup}
                    />
                  </article>

                  {headings.length > 1 && (
                    <nav className="sticky top-10 hidden w-52 shrink-0 self-start xl:block">
                      <MonoLabel className="mb-3">On this page</MonoLabel>
                      <ul className="max-h-[70vh] space-y-0.5 overflow-y-auto border-l border-[var(--ws-line)]/[0.07]">
                        {headings.map(h => (
                          <li key={h.id}>
                            <button
                              onClick={() => document.getElementById(h.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
                              className={cn('-ml-px block w-full truncate border-l border-transparent py-1 text-left text-[12.5px] text-gray-500 transition-colors hover:border-[var(--ws-accent)] hover:text-[var(--ws-ink)]', h.level === 3 ? 'pl-6' : 'pl-3')}
                            >
                              {h.text}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </nav>
                  )}
                </div>
              )}

              {/* Sources */}
              {result?.report && view === 'sources' && (
                <SourcesPanel sources={result.sources} cited={cited} further={result.further_reading} />
              )}

              {/* Activity log */}
              {result?.report && view === 'activity' && (
                <div className="mx-auto max-w-2xl px-6 py-8">
                  {streamLog.length === 0 ? (
                    <p className="text-center text-[13px] text-gray-500">This report was loaded from history — no live activity was recorded.</p>
                  ) : (
                    <ol className="space-y-1 font-mono text-[12px]">
                      {streamLog.map((line, i) => {
                        const m = /^\[(\w+)\]\s*(.*)$/.exec(line)
                        return (
                          <li key={i} className="flex gap-3 rounded-lg px-3 py-2 hover:bg-[var(--ws-overlay)]/[0.02]">
                            <span className="w-6 shrink-0 text-right text-gray-700">{i + 1}</span>
                            <span className="w-24 shrink-0 text-[var(--ws-accent-soft)]">{m ? m[1] : '·'}</span>
                            <span className="text-gray-400">{m ? m[2] : line}</span>
                          </li>
                        )
                      })}
                    </ol>
                  )}
                  {stats?.providers && Object.keys(stats.providers).length > 0 && (
                    <p className="mt-6 px-3 font-mono text-[11px] text-gray-600">
                      Search providers used: {Object.entries(stats.providers).map(([k, v]) => `${k} ×${v}`).join(' · ')}
                    </p>
                  )}
                </div>
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Presentational helpers
// ---------------------------------------------------------------------------

const PLACEHOLDERS: Record<ResearchMode, string> = {
  auto: "Ask anything — e.g. 'How do mixture-of-experts models route tokens?'",
  general: "e.g. 'Does remote work reduce productivity? What does the evidence say?'",
  paper: "Paste a paper link or title — e.g. 'https://arxiv.org/abs/1706.03762'",
  compare: "e.g. 'PostgreSQL vs ClickHouse vs DuckDB for analytics'",
  news: "e.g. 'Latest developments in EU AI Act enforcement'",
  explain: "e.g. 'How do vector databases work?'",
}

const SUGGESTIONS: { tag: string; q: string; mode: ResearchMode }[] = [
  { tag: 'Study a paper', q: 'Attention Is All You Need https://arxiv.org/abs/1706.03762', mode: 'paper' },
  { tag: 'Compare', q: 'LangGraph vs CrewAI vs AutoGen for production agents', mode: 'compare' },
  { tag: 'Analyst brief', q: 'Latest developments in open-weight LLM releases', mode: 'news' },
  { tag: 'Learn', q: 'How does retrieval-augmented generation work?', mode: 'explain' },
]

function QueryRow({ text, done, delay, gap }: { text: string; done: boolean; delay: number; gap?: boolean }) {
  return (
    <li className="flex items-start gap-2.5 rounded-lg px-2 py-1.5 animate-in fade-in slide-in-from-left-2" style={{ animationDelay: `${delay}ms` }}>
      <span className={cn('mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border', done ? 'border-emerald-400/30 text-emerald-300' : 'border-[var(--ws-line)]/15 text-gray-600')}>
        {done ? <Check className="h-2.5 w-2.5" /> : <span className="h-1 w-1 rounded-full bg-current" />}
      </span>
      <p className="text-[12.5px] leading-snug text-gray-400">
        {gap && <span className="mr-1.5 font-mono text-[9.5px] uppercase tracking-wider text-[var(--ws-accent-soft)]">gap</span>}
        {text}
      </p>
    </li>
  )
}

function WarningList({ warnings }: { warnings: string[] }) {
  if (!warnings.length) return null
  return (
    <div className="mb-6 space-y-1.5 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3">
      {warnings.map((w, i) => (
        <p key={i} className="flex items-start gap-2 text-[12.5px] leading-snug text-amber-200/90">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {w}
        </p>
      ))}
    </div>
  )
}

const AVATAR_TONES = ['var(--ws-accent-soft)', '#a0c3ec', '#c4b5fd', '#86efac', '#fca5a5']
function SourceAvatar({ host }: { host: string }) {
  const tone = AVATAR_TONES[[...host].reduce((n, c) => n + c.charCodeAt(0), 0) % AVATAR_TONES.length]
  return (
    <span
      className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border font-mono text-[10.5px] uppercase"
      style={{ color: tone, borderColor: `${tone}33`, backgroundColor: `${tone}14` }}
    >
      {host.charAt(0)}
    </span>
  )
}

function NotebookEntry({ icon: Icon, label, done, waiting, badge, children }: { icon: LucideIcon; label: string; done?: boolean; waiting?: string; badge?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <li className="relative animate-in fade-in slide-in-from-bottom-2">
      <span className={cn(
        'absolute -left-[37px] top-0 flex h-6 w-6 items-center justify-center rounded-full border',
        done ? 'border-[var(--ws-line)]/15 bg-[var(--ws-surface-111113)] text-[var(--ws-accent-soft)]' : 'border-[var(--ws-accent)]/50 bg-[var(--ws-surface-1a120b)] text-[var(--ws-accent-soft)] shadow-[0_0_16px_rgba(var(--ws-accent-rgb),0.35)]'
      )}>
        {done ? <Icon className="h-3 w-3" /> : <Loader2 className="h-3 w-3 animate-spin" />}
      </span>
      <div className="ws-panel relative overflow-hidden p-4">
        {!done && <span className="lab-beam pointer-events-none absolute inset-y-0 w-1/3 bg-gradient-to-r from-transparent via-[var(--ws-accent)]/[0.06] to-transparent" />}
        <div className="mb-2.5 flex items-center gap-2.5">
          <span className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-gray-400">{label}</span>
          {badge && <span className="ml-auto">{badge}</span>}
        </div>
        {children || (waiting && <p className="text-[13px] text-gray-500">{waiting}</p>)}
      </div>
    </li>
  )
}

// Static diagram of the research graph (with the analyze → search loop)
function GraphFlow() {
  const nodes = [
    { icon: Brain, label: 'Plan', sub: 'format + search angles' },
    { icon: Search, label: 'Search', sub: 'web, news & papers in parallel' },
    { icon: BookOpen, label: 'Read', sub: 'pages & PDFs, every angle' },
    { icon: Brain, label: 'Analyze', sub: 'evidence, conflicts, gaps' },
    { icon: FileText, label: 'Report', sub: 'structured, every claim cited' },
  ]
  return (
    <div className="relative">
      <div className="grid grid-cols-5 gap-2">
        {nodes.map((n, i) => (
          <div key={n.label} className="relative">
            <div className="rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-surface-0b0b0c)] p-3">
              <div className="mb-3 flex items-center justify-between">
                <n.icon className="h-4 w-4 text-[var(--ws-accent-soft)]" strokeWidth={1.5} />
                <span className="font-mono text-[10px] text-gray-700">0{i + 1}</span>
              </div>
              <p className="text-[13px] text-[var(--ws-ink)]">{n.label}</p>
              <p className="mt-0.5 text-[11.5px] leading-snug text-gray-500">{n.sub}</p>
            </div>
            {i < nodes.length - 1 && (
              <span className="absolute -right-2 top-1/2 z-10 flex h-4 w-4 -translate-y-1/2 items-center justify-center rounded-full border border-[var(--ws-line)]/10 bg-[var(--ws-surface-0a0a0a)]">
                <ChevronRight className="h-2.5 w-2.5 text-gray-500" />
              </span>
            )}
          </div>
        ))}
      </div>
      <svg className="mt-1 h-10 w-full overflow-visible" viewBox="0 0 500 40" preserveAspectRatio="none" aria-hidden>
        <path d="M 350 0 C 350 34, 150 34, 150 0" fill="none" stroke="rgba(var(--ws-accent-rgb),0.45)" strokeWidth="1" vectorEffect="non-scaling-stroke" className="lab-dash" />
      </svg>
      <p className="-mt-3 text-center font-mono text-[10px] uppercase tracking-[0.16em] text-[var(--ws-accent-soft)]/70">searches again to fill gaps it finds</p>
    </div>
  )
}

export default function WebResearchAgentPage() {
  return (
    <Suspense fallback={
      <div className="flex h-full items-center justify-center bg-[var(--ws-surface-0a0a0a)]">
        <Loader2 className="h-5 w-5 animate-spin text-[var(--ws-accent-soft)]" />
      </div>
    }>
      <WebResearchAgentContent />
    </Suspense>
  )
}
