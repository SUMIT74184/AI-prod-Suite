'use client'

import { FileText, Globe, MessageSquare, SlidersHorizontal } from 'lucide-react'
import { A, B, Bullets, C, DocsPage, Faq, H, Note, Section, Steps, Table, idx } from '@/components/docs/kit'

// Facts on this page come from the code; keep them in sync when limits change:
//   backend/app/web_research_agent/modes.py     report formats
//   backend/app/web_research_agent/config.py    DEPTHS, TIME_RANGES, per-domain and page limits
//   backend/app/web_research_agent/tools/       search providers and scholarly indexes
//   backend/app/routers/web_research.py         MAX_QUERY_CHARS, follow-up rules
//   frontend/lib/web-research/index.ts          labels shown in the UI

const TOC = [
  ['how', 'How the agent works'],
  ['start', 'Run your first research'],
  ['formats', 'Report formats'],
  ['options', 'Depth, time and sites'],
  ['report', 'Read and export the report'],
  ['followup', 'Ask follow-up questions'],
  ['setup', 'What it needs'],
  ['limits', 'Limits'],
  ['trouble', 'Troubleshooting'],
] as const
const n = (id: (typeof TOC)[number][0]) => idx(TOC.findIndex(t => t[0] === id) + 1)

export default function WebResearchDocsPage() {
  return (
    <DocsPage
      module="Web Research"
      moduleHref="/modules/web-research-agent"
      title="Web Research"
      intro="Ask a question and an agent searches the web, reads the best pages and writes a structured report. Every claim in it links to the source it came from."
      cards={[
        { icon: Globe, title: 'Searches and reads for you', body: 'Plans several searches, reads the most useful pages, and searches again to fill gaps.', anchor: '#how' },
        { icon: FileText, title: 'Report formats', body: 'A research report, paper study guide, comparison, analyst brief or explainer.', anchor: '#formats' },
        { icon: SlidersHorizontal, title: 'You control the sources', body: 'Choose how deep to go, how recent, and which sites to use or avoid.', anchor: '#options' },
        { icon: MessageSquare, title: 'Follow-up questions', body: 'Ask about anything in the report, answered from the same sources.', anchor: '#followup' },
      ]}
      toc={TOC}
      ctaText={<>What should the agent <span className="text-[var(--ws-accent-soft)]">look into?</span></>}
      ctaLabel="Open Web Research"
    >
      <Section id="how" index={n('how')} title="How the agent works">
        <p>A research run goes through five stages. You can watch each one live while it works:</p>
        <Steps>
          <li><B>Plan</B>: picks the report format (in Auto) and splits your question into several search angles.</li>
          <li><B>Search</B>: runs those searches in parallel on the web, plus scholarly indexes when that&apos;s on.</li>
          <li><B>Read sources</B>: opens the most promising pages and pulls out their text, taking at most two pages from any one site so a single site can&apos;t dominate.</li>
          <li><B>Analyze</B>: weighs the evidence and looks for gaps. If it finds any, it searches again to fill them (more rounds at deeper settings).</li>
          <li><B>Write report</B>: writes the report in the chosen format, citing a numbered source for each claim.</li>
        </Steps>
        <Note>
          The report is written by a language model from what it found. Citations show where each claim came from, so
          check the sources before relying on an important number or quote.
        </Note>
      </Section>

      <Section id="start" index={n('start')} title="Run your first research">
        <Steps>
          <li>Open <A href="/modules/web-research-agent">Web Research</A>.</li>
          <li>Type a question, paste a link to a paper, or name the things to compare. Or click one of the suggestions to start from an example.</li>
          <li>Pick a <B>Report format</B> (or leave it on Auto) and, if you like, change the depth, time range or sites.</li>
          <li>Click <B>Research</B> or press Enter (Shift+Enter adds a new line).</li>
        </Steps>
        <p>
          A standard run usually takes one to a few minutes. The left side shows the agent&apos;s progress; the right side
          shows a live notebook with the plan, what it&apos;s reading, and the report as it&apos;s written.
        </p>
        <H>Write questions the agent can research</H>
        <Bullets>
          <li>Be specific: &ldquo;Does remote work reduce productivity? What does the evidence say?&rdquo; works better than &ldquo;remote work&rdquo;.</li>
          <li>For comparisons, name each option: &ldquo;PostgreSQL vs ClickHouse vs DuckDB for analytics&rdquo;.</li>
          <li>For a paper, include its title or link, such as an arXiv URL.</li>
        </Bullets>
      </Section>

      <Section id="formats" index={n('formats')} title="Report formats">
        <p>The format decides who the report is written for and which sections it has, so similar questions always get reports with the same shape.</p>
        <Table
          head={['Format', 'Best for', 'What the report contains']}
          rows={[
            ['Auto', 'When you’re not sure', 'The agent picks one of the formats below from your question.'],
            ['Research report', 'A well-sourced answer to any question', 'Bottom line, TL;DR, key findings, an evidence table rating how strong each claim is, where sources disagree, open questions.'],
            ['Paper study guide', 'Understanding a paper or academic topic', 'The problem, the method explained, results, limitations, a glossary and self-check questions. Always searches scholarly indexes.'],
            ['Comparison', 'Choosing between options', 'Side-by-side tables, trade-offs and “choose X when…” guidance.'],
            ['Analyst brief', 'Recent events and news', 'What happened, a timeline, key numbers, the players involved and what to watch next.'],
            ['Explainer', 'Learning a concept from scratch', 'Intuition first, then a worked example, then depth and a learning path.'],
          ]}
        />
      </Section>

      <Section id="options" index={n('options')} title="Depth, time and sites">
        <Table
          head={['Option', 'Choices', 'What it does']}
          rows={[
            ['Depth', 'Quick · Standard · Deep', 'Quick reads about 5 sources in one round. Standard reads about 12 in up to two rounds. Deep reads about 25 in up to three rounds. Deeper is more thorough but slower and uses more of your AI budget.'],
            ['Time', 'Any time · Past day · week · month · year', 'Only use results published in that period. Useful for news and fast-moving topics.'],
            ['Scholarly sources', 'On / off', 'Also search OpenAlex, arXiv and Semantic Scholar for papers. Always on for Paper study guide.'],
            ['Domains → Only these sites', 'e.g. arxiv.org, nature.com', 'Search only these sites.'],
            ['Domains → Never these sites', 'e.g. pinterest.com, quora.com', 'Never use these sites.'],
          ]}
        />
        <p>Sites a workspace owner blocked in <A href="/modules/settings?tab=parental">Settings → Parental controls</A> are always skipped.</p>
      </Section>

      <Section id="report" index={n('report')} title="Read and export the report">
        <p>When the run finishes, the right side has three tabs:</p>
        <Table
          head={['Tab', 'What’s in it']}
          rows={[
            ['Report', 'The finished report, with an “On this page” outline. Each claim cites the id of the source it came from.'],
            ['Sources', 'Every page the agent read, by id. Pages marked “not cited” were read but not used in the report.'],
            ['Activity', 'The step-by-step log of what the agent searched, read and decided.'],
          ]}
        />
        <p>Buttons above the report:</p>
        <Bullets>
          <li><B>Copy</B>: copies the report, with your follow-up questions and answers, as Markdown.</li>
          <li><B>.bib</B>: downloads the sources as BibTeX citations for Zotero, Mendeley or LaTeX.</li>
          <li><B>Export .md</B>: downloads the report, including your follow-up questions and answers, as a Markdown file.</li>
        </Bullets>
        <p>
          Every run is saved in the current workspace and listed under Web Research in the sidebar. Opening one from history
          shows the report and sources; the live activity of the original run isn&apos;t kept. If Slack or Discord
          notifications are set up in <A href="/modules/settings?tab=notifications">Settings → Notifications</A>, a message is
          posted when a report finishes.
        </p>
      </Section>

      <Section id="followup" index={n('followup')} title="Ask follow-up questions">
        <p>
          Under the report, use <B>Ask a follow-up</B> to ask about anything in it. By default the answer uses only the
          sources the agent already read, so it&apos;s quick and stays consistent with the report.
        </p>
        <p>
          Tick <B>Also search the web for new sources</B> when the question goes beyond the report. The agent then searches
          and reads new pages first, and later follow-ups can cite those too. Answers marked <C>web</C> used a new search.
        </p>
      </Section>

      <Section id="setup" index={n('setup')} title="What it needs">
        <Table
          head={['Need', 'Why', 'Who sets it up']}
          rows={[
            ['An AI model', 'Plans the searches, analyzes the evidence and writes the report.', <span key="m">A workspace owner, in <A href="/modules/settings?tab=ai">Settings → AI models</A>.</span>],
            ['Editor role', 'Running research and follow-ups changes the workspace.', <span key="r">A workspace owner, in <A href="/modules/settings?tab=members">Settings → Members</A>.</span>],
            ['A search provider (optional)', 'Without one, free web search is used, which can be slow or rate-limited. A note under the options says so.', <span key="s">Whoever runs the server: <C>TAVILY_API_KEY</C>, <C>BRAVE_API_KEY</C> or <C>SEARXNG_URL</C> in <C>backend/.env</C>.</span>],
          ]}
        />
      </Section>

      <Section id="limits" index={n('limits')} title="Limits">
        <Table
          head={['What', 'Limit']}
          rows={[
            ['Question', 'Up to 2,000 characters.'],
            ['Pages per site', 'At most 2 pages from any one site per run.'],
            ['Page fetches', 'A page that doesn’t answer within about 12 seconds is skipped.'],
            ['Pages the agent can’t read', 'Pages behind a login or paywall, and many PDFs and video pages, are skipped or only partly read.'],
          ]}
        />
      </Section>

      <Section id="trouble" index={n('trouble')} title="Troubleshooting">
        <Faq items={[
          ['The run is slow or finds few sources', <span key="1">The server is using free web search, which is rate-limited. Try again in a minute, use Quick depth, or ask whoever runs ProdSuite to add a <C>TAVILY_API_KEY</C> or <C>BRAVE_API_KEY</C>.</span>],
          ['The report misses recent events', 'Set Time to Past week or Past month, or use the Analyst brief format.'],
          ['The report relies on low-quality sites', 'Add them under Domains → Never these sites, or list trusted sites under Only these sites, and run again.'],
          ['“Research run not found. Run the research again.”', 'The run is no longer available for follow-ups. Run the research again.'],
          ['“This report has no saved sources”', 'The report was made with an older version. Tick Also search the web for new sources, or run the research again.'],
          ['“Research failed”', 'The AI model was slow, out of quota, or not set up. Check Settings → AI models, then run again.'],
        ]} />
      </Section>
    </DocsPage>
  )
}
