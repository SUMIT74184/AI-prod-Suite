import Link from 'next/link'
import { ArrowRight, ArrowUpRight, Check, CircleDashed, GitBranch, Layers, Quote, Radio, ShieldCheck, Terminal } from 'lucide-react'
import { SiteNav, SiteFooter } from '@/components/marketing/site-chrome'
import { ModuleShowcase } from '@/components/marketing/module-showcase'
import { ReviewPipeline } from '@/components/marketing/review-pipeline'
import { AgentStage } from '@/components/marketing/agent-orchestra'
import { Typewriter } from '@/components/marketing/motion'

const STACK = ['LangGraph', 'FastAPI', 'Gemini', 'OpenRouter', 'Anthropic', 'OpenAI', 'ChromaDB', 'Next.js']

const PRINCIPLES = [
  { icon: Layers, title: 'Decomposition', body: 'Hard problems are split into narrow sub-tasks. Each agent owns one lens (logic, security, retrieval, synthesis) and is prompted for exactly that.' },
  { icon: ShieldCheck, title: 'Verification', body: 'A validation pass scores every finding for confidence, then de-duplication merges overlapping claims from different specialists.' },
  { icon: Quote, title: 'Grounding', body: 'Answers are retrieved, not recalled. Every claim in a research report links back to a page, timestamp or URL.' },
  { icon: Radio, title: 'Observability', body: 'Each graph node streams its state over SSE, so you can follow a run step by step and stop it when you need to.' },
]

const btnPrimary = 'inline-flex h-10 items-center gap-2 rounded-md bg-white px-4 text-[14px] font-medium text-black transition-colors hover:bg-neutral-200'
const btnSecondary = 'inline-flex h-10 items-center gap-2 rounded-md border border-white/[0.12] bg-white/[0.02] px-4 text-[14px] font-medium text-white transition-colors hover:bg-white/[0.06]'
const h2 = 'text-[34px] font-semibold leading-[1.1] tracking-[-0.03em] text-white md:text-[44px]'

function Eyebrow({ children }: { children: React.ReactNode }) {
  return <p className="mb-4 text-[13px] font-medium text-[#ff7a17]">{children}</p>
}

/* ─── Hero product mockup: a finished code-review run ─── */

const GRAPH: [string, string[]][] = [
  ['Context', ['context_builder']],
  ['Specialists', ['agent_bug', 'agent_security', 'agent_performance', 'agent_architecture', 'agent_quality']],
  ['Verification', ['validate_findings', 'deduplicate_findings']],
  ['Synthesis', ['aggregate_report', 'generate_fixes', 'generate_tests']],
]

const DIFF: [number, ' ' | '-' | '+', string][] = [
  [40, ' ', 'async def get_user(db, user_id: str):'],
  [41, '-', '    q = f"SELECT * FROM users WHERE id = {user_id}"'],
  [42, '-', '    return await db.fetch(q)'],
  [41, '+', '    q = "SELECT * FROM users WHERE id = $1"'],
  [42, '+', '    return await db.fetch(q, user_id)'],
  [43, ' ', ''],
  [86, ' ', 'async def load_invoices(db, orders):'],
  [87, ' ', '    for order in orders:'],
  [88, ' ', '        order.items = await load_items(order.id)'],
]

const FINDINGS = [
  { sev: 'High', tone: 'text-red-300 bg-red-500/10', agent: 'agent_security', line: 'L41', title: 'SQL built from user input', conf: 96 },
  { sev: 'Medium', tone: 'text-amber-300 bg-amber-500/10', agent: 'agent_performance', line: 'L88', title: 'N+1 query inside loop', conf: 88 },
  { sev: 'Low', tone: 'text-sky-300 bg-sky-500/10', agent: 'agent_quality', line: 'L12', title: 'Unclear variable name tmp2', conf: 71 },
]

function ReviewRunMockup() {
  return (
    <div className="overflow-hidden rounded-xl border border-white/[0.08] bg-[#0f1011]">
      {/* Title bar */}
      <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2 text-[12.5px] text-gray-500">
          <span className="text-gray-300">Code Reviewer</span>
          <span>/</span>
          <span className="truncate font-mono text-[12px]">api/repositories/users.py</span>
        </div>
        <span className="hidden items-center gap-1.5 rounded-md bg-emerald-500/10 px-2 py-0.5 text-[11.5px] font-medium text-emerald-300 sm:inline-flex">
          <Check className="h-3 w-3" /> Completed in 4.8s
        </span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[200px_minmax(0,1fr)_300px]">
        {/* Graph */}
        <aside className="hidden border-r border-white/[0.06] p-3 lg:block">
          {GRAPH.map(([group, nodes]) => (
            <div key={group} className="mb-3 last:mb-0">
              <p className="px-2 pb-1 text-[11px] font-medium text-gray-600">{group}</p>
              {nodes.map(n => (
                <div key={n} className="flex items-center gap-2 rounded px-2 py-[3px] font-mono text-[11px] text-gray-400">
                  <Check className="h-3 w-3 shrink-0 text-emerald-400/80" />
                  <span className="truncate">{n}</span>
                </div>
              ))}
            </div>
          ))}
          <div className="flex items-center gap-2 rounded bg-white/[0.04] px-2 py-[3px] font-mono text-[11px] text-white">
            <CircleDashed className="h-3 w-3 shrink-0 text-[#ff7a17]" />
            finalize_review
          </div>
        </aside>

        {/* Diff */}
        <div className="min-w-0 border-b border-white/[0.06] py-3 lg:border-b-0">
          <div className="overflow-x-auto font-mono text-[12px] leading-[22px]">
            {DIFF.map(([ln, sign, code], i) => (
              <div
                key={i}
                className={
                  sign === '-' ? 'bg-red-500/[0.08] text-red-200/90' : sign === '+' ? 'bg-emerald-500/[0.08] text-emerald-200/90' : 'text-gray-400'
                }
              >
                <span className="inline-block w-12 select-none pr-3 text-right text-gray-600">{ln}</span>
                <span className="inline-block w-4 select-none text-gray-600">{sign}</span>
                <span className="whitespace-pre pr-4">{code}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Findings */}
        <div className="border-white/[0.06] p-3 lg:border-l">
          <p className="px-1 pb-2 text-[11px] font-medium text-gray-500">3 findings · verified</p>
          <div className="space-y-2">
            {FINDINGS.map(f => (
              <div key={f.title} className="rounded-lg border border-white/[0.06] bg-[#141516] p-3">
                <div className="flex items-center gap-2">
                  <span className={`rounded px-1.5 py-0.5 text-[10.5px] font-medium ${f.tone}`}>{f.sev}</span>
                  <span className="font-mono text-[10.5px] text-gray-500">{f.line}</span>
                  <span className="ml-auto font-mono text-[10.5px] text-gray-500">{f.conf}%</span>
                </div>
                <p className="mt-2 text-[13px] text-gray-200">{f.title}</p>
                <p className="mt-1 font-mono text-[10.5px] text-gray-500">{f.agent}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

export default function LandingPage() {
  return (
    <div className="min-h-screen overflow-x-hidden bg-[#0a0a0a] font-sans text-white selection:bg-[#ff7a17]/30">
      <SiteNav />

      {/* ─── Hero ─── */}
      <section className="pt-28 md:pt-36">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-14 px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] lg:gap-6">
          <div>
            <div className="lab-enter">
              <Link
                href="#pipeline"
                className="inline-flex items-center gap-2 rounded-md border border-white/[0.08] px-2.5 py-1 text-[12.5px] text-gray-400 transition-colors hover:border-white/[0.16] hover:text-white"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-[#ff7a17]" />
                Five-agent review graph now available
                <ArrowRight className="h-3 w-3" />
              </Link>
            </div>

            <div className="lab-enter" style={{ animationDelay: '50ms' }}>
              <p className="mt-8 select-none font-mono text-[44px] leading-none tracking-[0.12em] sm:text-6xl lg:text-[68px]">
                <Typewriter text="PRODSUITE" startDelay={500} textClassName="lab-text-gradient" caretClassName="text-[#ff7a17]" />
              </p>
            </div>

            <div className="lab-enter" style={{ animationDelay: '100ms' }}>
              <h1 className="mt-7 max-w-xl text-[34px] font-semibold leading-[1.1] tracking-[-0.035em] text-white sm:text-[44px] lg:text-[48px]">
                Code review and research, run by specialist agents.
              </h1>
            </div>
            <div className="lab-enter" style={{ animationDelay: '200ms' }}>
              <p className="mt-6 max-w-xl text-[17px] leading-[1.6] text-gray-400">
                ProdSuite sends each task through a pipeline of focused AI agents. They review your diffs, read your documents and search the web. Every step streams back to you with sources and confidence scores.
              </p>
            </div>
            <div className="lab-enter" style={{ animationDelay: '300ms' }}>
              <div className="mt-9 flex flex-wrap items-center gap-3">
                <Link href="/sign-up" className={btnPrimary}>
                  Get started
                  <ArrowRight className="h-4 w-4" />
                </Link>
                <Link href="/modules/code-reviewer/docs" className={btnSecondary}>
                  Read the docs
                </Link>
              </div>
            </div>
          </div>

          <div className="lab-enter relative" style={{ animationDelay: '250ms' }}>
            <AgentStage />
          </div>
        </div>

        <div className="mx-auto mt-20 max-w-6xl px-6 md:mt-28">
          <ReviewRunMockup />
        </div>
      </section>

      {/* ─── Stack ─── */}
      <section className="mt-20 border-y border-white/[0.06]">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-6 py-8 md:flex-row md:items-center md:justify-between">
          <p className="shrink-0 text-[13px] text-gray-500">Built on an open, model-agnostic stack</p>
          <ul className="flex flex-wrap gap-x-8 gap-y-3">
            {STACK.map(s => (
              <li key={s} className="text-[15px] font-medium tracking-[-0.01em] text-gray-500">
                {s}
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* ─── Architecture ─── */}
      <section id="agents" className="scroll-mt-20 py-24 md:py-32">
        <div className="mx-auto max-w-6xl px-6">
          <div className="grid gap-8 lg:grid-cols-2 lg:items-end">
            <div>
              <Eyebrow>Architecture</Eyebrow>
              <h2 className={h2}>One orchestrator, many specialists.</h2>
            </div>
            <p className="max-w-xl text-[16px] leading-[1.6] text-gray-400">
              Instead of asking one model to do everything, ProdSuite runs work through a LangGraph state machine. Each node is a specialist with its own prompt, tools and output schema. The orchestrator decides what runs next.
            </p>
          </div>

          <div className="mt-14 grid overflow-hidden rounded-xl border border-white/[0.08] md:grid-cols-3">
            {[
              { k: 'Orchestrator', t: 'Plans and routes', d: 'Builds context, decides whether more files are needed, and dispatches each specialist in turn within provider rate limits.', code: 'graph.add_conditional_edges(…)' },
              { k: 'Specialists', t: 'Narrow, deep expertise', d: 'Bug, security, performance, architecture and quality reviewers. Planners, searchers, readers and analysts for research.', code: 'state.raw_findings += findings' },
              { k: 'Synthesiser', t: 'Verifies and writes', d: 'Validates confidence, merges duplicates, aggregates a report, then drafts fixes and regression tests.', code: 'finalize_review → END' },
            ].map((c, i) => (
              <div key={c.k} className={`bg-[#0f1011] p-6 md:p-8 ${i > 0 ? 'border-t border-white/[0.08] md:border-l md:border-t-0' : ''}`}>
                <p className="text-[13px] text-gray-500">{c.k}</p>
                <h3 className="mt-2 text-[20px] font-medium tracking-[-0.02em] text-white">{c.t}</h3>
                <p className="mt-3 text-[14.5px] leading-[1.6] text-gray-400">{c.d}</p>
                <code className="mt-8 block rounded-md border border-white/[0.06] bg-[#0a0a0a] px-3 py-2 font-mono text-[12px] text-gray-400">{c.code}</code>
              </div>
            ))}
          </div>

          <dl className="mt-6 grid grid-cols-2 gap-y-8 md:grid-cols-4">
            {[
              ['5', 'Specialist reviewers'],
              ['12', 'Nodes in the review graph'],
              ['5', 'Research modules'],
              ['4', 'LLM providers'],
            ].map(([v, l]) => (
              <div key={l} className="border-l border-white/[0.08] pl-5">
                <dd className="text-[32px] font-semibold tracking-[-0.03em] text-white">{v}</dd>
                <dt className="mt-1 text-[13px] text-gray-500">{l}</dt>
              </div>
            ))}
          </dl>
        </div>
      </section>

      {/* ─── Pipeline ─── */}
      <section id="pipeline" className="scroll-mt-20 border-t border-white/[0.06] py-24 md:py-32">
        <div className="mx-auto max-w-6xl px-6">
          <div className="mb-14 flex flex-col justify-between gap-6 lg:flex-row lg:items-end">
            <div>
              <Eyebrow>Review pipeline</Eyebrow>
              <h2 className={`max-w-2xl ${h2}`}>From diff to verified review in twelve steps.</h2>
            </div>
            <p className="flex items-center gap-2 text-[13.5px] text-gray-500">
              <GitBranch className="h-4 w-4" />
              GitHub, GitLab, the CLI, or a pasted snippet
            </p>
          </div>
          <ReviewPipeline />
        </div>
      </section>

      {/* ─── Modules ─── */}
      <section id="modules" className="scroll-mt-20 border-t border-white/[0.06] py-24 md:py-32">
        <div className="mx-auto max-w-6xl px-6">
          <div className="mb-12 max-w-2xl">
            <Eyebrow>The suite</Eyebrow>
            <h2 className={h2}>Every tool in one workspace.</h2>
            <p className="mt-5 text-[16px] leading-[1.6] text-gray-400">Each module is its own agent system. They share one workspace, one vector store and one set of model providers.</p>
          </div>
          <ModuleShowcase />
        </div>
      </section>

      {/* ─── Principles ─── */}
      <section id="research" className="scroll-mt-20 border-t border-white/[0.06] py-24 md:py-32">
        <div className="mx-auto max-w-6xl px-6">
          <div className="mb-12 max-w-2xl">
            <Eyebrow>Principles</Eyebrow>
            <h2 className={h2}>Built like a research system, not a chatbot.</h2>
          </div>
          <div className="grid overflow-hidden rounded-xl border border-white/[0.08] md:grid-cols-2">
            {PRINCIPLES.map((p, i) => (
              <div
                key={p.title}
                className={`bg-[#0f1011] p-6 md:p-8 ${i > 0 ? 'border-t border-white/[0.08]' : ''} ${i === 1 ? 'md:border-t-0' : ''} ${i % 2 === 1 ? 'md:border-l' : ''}`}
              >
                <p.icon className="h-5 w-5 text-gray-400" strokeWidth={1.75} />
                <h3 className="mt-5 text-[18px] font-medium tracking-[-0.02em] text-white">{p.title}</h3>
                <p className="mt-2 max-w-md text-[14.5px] leading-[1.6] text-gray-400">{p.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ─── CLI ─── */}
      <section className="border-t border-white/[0.06] py-24 md:py-32">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-12 px-6 lg:grid-cols-[1fr_1.15fr]">
          <div>
            <Eyebrow>Command line</Eyebrow>
            <h2 className={h2}>Run reviews from your terminal.</h2>
            <p className="mt-5 max-w-lg text-[16px] leading-[1.6] text-gray-400">
              The <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[14px] text-gray-200">ai-reviewer</code> CLI runs the same agents on a single file or a whole directory, and writes a Markdown report you can commit next to your code.
            </p>
            <Link href="/modules/code-reviewer/docs" className="mt-7 inline-flex items-center gap-1.5 text-[14px] font-medium text-white transition-colors hover:text-[#ff7a17]">
              CLI documentation
              <ArrowUpRight className="h-4 w-4" />
            </Link>
          </div>
          <div className="overflow-hidden rounded-xl border border-white/[0.08] bg-[#0f1011]">
            <div className="flex items-center gap-2 border-b border-white/[0.06] px-4 py-2.5">
              <Terminal className="h-3.5 w-3.5 text-gray-500" />
              <span className="text-[12px] text-gray-500">Terminal</span>
            </div>
            <div className="space-y-1 overflow-x-auto p-5 font-mono text-[12.5px] leading-6">
              <p className="whitespace-pre text-white">
                <span className="text-gray-500">$ </span>ai-reviewer dir ./src -e .ts,.py -o review.md
              </p>
              {[
                ['text-gray-500', 'scanning 23 files · gemini-2.5-flash'],
                ['text-gray-400', 'api/auth.ts             2 issues'],
                ['text-gray-400', 'services/billing.py     1 issue'],
                ['text-red-300/90', '  high    SQL built from user input     L42'],
                ['text-amber-300/90', '  medium  N+1 query in invoice loop     L88'],
                ['text-sky-300/90', '  low     unclear name `tmp2`           L12'],
                ['text-emerald-300', 'wrote review.md (3 findings, 4.8s)'],
              ].map(([c, t], i) => (
                <p key={i} className={`whitespace-pre ${c}`}>
                  {t}
                </p>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* ─── CTA ─── */}
      <section className="border-t border-white/[0.06] py-24 md:py-32">
        <div className="mx-auto max-w-6xl px-6">
          <div className="flex flex-col items-start justify-between gap-8 rounded-xl border border-white/[0.08] bg-[#0f1011] p-8 md:flex-row md:items-center md:p-12">
            <div>
              <h2 className="text-[30px] font-semibold leading-[1.15] tracking-[-0.03em] text-white md:text-[36px]">Start your first review.</h2>
              <p className="mt-3 max-w-md text-[15.5px] leading-[1.6] text-gray-400">Create a workspace in under a minute. Bring your own documents, repositories and model keys.</p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-3">
              <Link href="/sign-up" className={btnPrimary}>
                Create workspace
              </Link>
              <Link href="/sign-in" className={btnSecondary}>
                Sign in
              </Link>
            </div>
          </div>
        </div>
      </section>

      <SiteFooter />
    </div>
  )
}
