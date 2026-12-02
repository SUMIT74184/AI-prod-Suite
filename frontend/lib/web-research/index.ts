// Types and helpers for the Web Research Agent page.

export type ResearchMode = 'auto' | 'general' | 'paper' | 'compare' | 'news' | 'explain'
export type ResearchDepth = 'quick' | 'standard' | 'deep'
export type TimeRange = 'any' | 'day' | 'week' | 'month' | 'year'

export interface ResearchOptions {
  mode: ResearchMode
  depth: ResearchDepth
  time_range: TimeRange
  include_domains: string[]
  exclude_domains: string[]
  academic: boolean
}

export const DEFAULT_OPTIONS: ResearchOptions = {
  mode: 'auto',
  depth: 'standard',
  time_range: 'any',
  include_domains: [],
  exclude_domains: [],
  academic: false,
}

export interface SourceCard {
  id: string
  url: string
  title: string
  site: string
  kind: 'web' | 'news' | 'paper' | 'pdf' | string
  word_count?: number
  published?: string
  authors?: string[]
  venue?: string
  year?: number | null
  citations?: number | null
  query?: string
  round?: number
  seed?: boolean
  abstract_only?: boolean
}

export interface FurtherReading {
  title: string
  url: string
  site: string
  snippet?: string
  kind?: string
  published?: string
}

export interface KeyPoint { point: string; sources: string[] }
export interface Contradiction { topic: string; positions?: string; sources: string[] }

export interface ResearchResult {
  run_id?: string
  title?: string
  mode?: string
  mode_label?: string
  options?: Partial<ResearchOptions>
  report: string
  sources: SourceCard[]
  further_reading: FurtherReading[]
  sub_queries: string[]
  iteration: number
  analysis?: {
    synthesis?: string
    key_points?: KeyPoint[]
    contradictions?: Contradiction[]
    gaps?: string[]
    confidence?: string
  }
  suggested_questions: string[]
  warnings: string[]
  stats?: {
    elapsed?: number
    sources_read?: number
    words_read?: number
    cited_sources?: number
    results_found?: number
    providers?: Record<string, number>
  }
  error?: string | null
}

export interface FollowupTurn {
  question: string
  answer?: string
  searched_web?: boolean
  new_sources?: SourceCard[]
  pending?: boolean
  error?: string
}

export const MODES: { id: ResearchMode; label: string; blurb: string }[] = [
  { id: 'auto', label: 'Auto', blurb: 'The agent picks the best format for your question' },
  { id: 'general', label: 'Research report', blurb: 'Balanced, sourced answer with an evidence table' },
  { id: 'paper', label: 'Paper study guide', blurb: 'Problem, method, results, limitations, glossary, self-check' },
  { id: 'compare', label: 'Comparison', blurb: 'Side-by-side table, trade-offs, “choose X when…”' },
  { id: 'news', label: 'Analyst brief', blurb: 'Timeline, key numbers, players, what to watch' },
  { id: 'explain', label: 'Explainer', blurb: 'Intuition first, worked example, learning path' },
]

export const DEPTHS: { id: ResearchDepth; label: string; blurb: string }[] = [
  { id: 'quick', label: 'Quick', blurb: '~5 sources · 1 round' },
  { id: 'standard', label: 'Standard', blurb: '~12 sources · 2 rounds' },
  { id: 'deep', label: 'Deep', blurb: '~25 sources · 3 rounds' },
]

export const TIME_RANGES: { id: TimeRange; label: string }[] = [
  { id: 'any', label: 'Any time' },
  { id: 'day', label: 'Past day' },
  { id: 'week', label: 'Past week' },
  { id: 'month', label: 'Past month' },
  { id: 'year', label: 'Past year' },
]

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

/** Reports saved before sources were structured stored plain URL strings. */
export function normaliseSources(raw: unknown): SourceCard[] {
  if (!Array.isArray(raw)) return []
  return raw.map((s, i) => {
    if (typeof s === 'string') return { id: `S${i + 1}`, url: s, title: hostOf(s), site: hostOf(s), kind: 'web' }
    return s as SourceCard
  })
}

export function normaliseResult(data: any): ResearchResult {
  return {
    run_id: data.run_id,
    title: data.title,
    mode: data.mode,
    mode_label: data.mode_label,
    options: data.options,
    report: data.report ?? '',
    sources: normaliseSources(data.sources),
    further_reading: data.further_reading ?? [],
    sub_queries: data.sub_queries ?? [],
    iteration: data.iteration ?? 0,
    analysis: data.analysis,
    suggested_questions: data.suggested_questions ?? [],
    warnings: data.warnings ?? [],
    stats: data.stats,
    error: data.error,
  }
}

/** Rebuild a research page (report + follow-up thread) from saved conversation messages. */
export function parseHistory(messages: { role: string; content: string }[]): {
  query: string
  result: ResearchResult | null
  followups: FollowupTurn[]
} {
  let query = ''
  let result: ResearchResult | null = null
  const followups: FollowupTurn[] = []
  let pendingQuestion = ''
  for (const m of messages) {
    if (m.role === 'user') {
      if (!query) query = m.content
      pendingQuestion = m.content
      continue
    }
    let parsed: any = null
    try {
      parsed = JSON.parse(m.content)
    } catch {
      parsed = null
    }
    if (parsed && parsed.type === 'followup') {
      followups.push({ question: pendingQuestion, answer: parsed.answer, searched_web: parsed.searched_web,
                       new_sources: parsed.new_sources ?? [] })
    } else if (!result) {
      result = parsed && typeof parsed === 'object' ? normaliseResult(parsed) : normaliseResult({ report: m.content })
    }
  }
  return { query, result, followups }
}

/** Turn [S3] citations into links to the source, so readers can check every claim. */
export function linkCitations(md: string, sources: SourceCard[]): string {
  const byId = new Map(sources.map(s => [s.id, s]))
  let inFence = false
  return md
    .split('\n')
    .map(line => {
      if (line.trim().startsWith('```')) inFence = !inFence
      if (inFence) return line
      return line.replace(/\[S(\d+)\](?![(\]])/g, (m, n) => {
        const s = byId.get(`S${n}`)
        if (!s) return m
        const title = (s.title || s.site).replace(/["\\\n]/g, ' ').slice(0, 120)
        return `[[S${n}]](${s.url} "${title}")`
      })
    })
    .join('\n')
}

/** BibTeX entries for every source, for researchers' reference managers. */
export function toBibtex(sources: SourceCard[]): string {
  const today = new Date().toISOString().slice(0, 10)
  const esc = (t: string) => t.replace(/[{}\\]/g, '').replace(/&/g, '\\&')
  return sources
    .map(s => {
      const year = s.year || (s.published ? parseInt(s.published.slice(0, 4), 10) : undefined)
      const first = (s.authors?.[0] || s.site || 'source').split(/[ ,]+/).filter(Boolean).pop() || 'source'
      const key = `${first.toLowerCase().replace(/[^a-z0-9]/g, '')}${year || ''}_${s.id.toLowerCase()}`
      const isPaper = s.kind === 'paper' || s.kind === 'pdf'
      const fields: [string, string | number | undefined][] = [
        ['title', `{${esc(s.title)}}`],
        ['author', s.authors?.length ? s.authors.map(esc).join(' and ') : undefined],
        [isPaper ? 'journal' : 'howpublished', isPaper ? (s.venue ? esc(s.venue) : undefined) : `\\url{${s.url}}`],
        ['year', year && !Number.isNaN(year) ? year : undefined],
        ['url', s.url],
        ['note', `Accessed ${today}${s.abstract_only ? '; abstract only' : ''}`],
      ]
      const body = fields
        .filter(([, v]) => v !== undefined && v !== '')
        .map(([k, v]) => `  ${k} = {${v}}`)
        .join(',\n')
      return `@${isPaper ? 'article' : 'misc'}{${key},\n${body}\n}`
    })
    .join('\n\n')
}

export function download(filename: string, text: string, type = 'text/markdown') {
  const blob = new Blob([text], { type: `${type};charset=utf-8` })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

export function slugFile(text: string): string {
  return (text || 'research').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'research'
}
