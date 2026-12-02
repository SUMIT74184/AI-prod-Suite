'use client'

import { ReactNode, useState } from 'react'
import Link from 'next/link'
import {
  AlertTriangle, ArrowLeft, ArrowRight, Bell, Check, Code2, Copy, FolderGit2, GitPullRequest, Shield, Terminal, Users,
} from 'lucide-react'

// Facts on this page come from the code; keep them in sync when limits change:
//   backend/app/routers/code_review.py      MAX_SNIPPET_BYTES
//   backend/app/services/git_fetcher.py     repo limits, extensions, skipped folders
//   backend/app/github/diff.py, reviewer.py PR limits and inline comments
//   backend/app/code_review_agent/post_processor.py  health score
//   frontend/bin/lumina.mjs                 CLI commands and options

function CopyBlock({ code, language = 'bash' }: { code: string; language?: string }) {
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

function SectionTitle({ index, children }: { index: string; children: ReactNode }) {
  return (
    <div className="mb-5 flex items-center gap-3 font-mono text-[11px] uppercase tracking-[0.18em] text-gray-500">
      <span className="text-[var(--ws-accent-soft)]">{index}</span>
      <span className="h-px w-8 bg-[var(--ws-overlay)]/15" />
      {children}
    </div>
  )
}

function Section({ id, index, title, children }: { id: string; index: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="mb-16 scroll-mt-8">
      <SectionTitle index={index}>{title}</SectionTitle>
      <div className="space-y-4 text-[14px] leading-relaxed text-gray-400">{children}</div>
    </section>
  )
}

function C({ children }: { children: ReactNode }) {
  return <code className="rounded-md border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.04] px-1.5 py-0.5 font-mono text-[12.5px] text-[var(--ws-accent-soft)]">{children}</code>
}

function H({ children }: { children: ReactNode }) {
  return <h3 className="pt-2 text-[16px] tracking-tight text-[var(--ws-ink)]">{children}</h3>
}

function Note({ tone = 'info', children }: { tone?: 'info' | 'warn'; children: ReactNode }) {
  return (
    <div className={tone === 'warn'
      ? 'flex gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.05] p-4 text-[13.5px] text-amber-100/90'
      : 'flex gap-3 rounded-xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.02] p-4 text-[13.5px] text-gray-300'}>
      {tone === 'warn' ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" /> : <Shield className="mt-0.5 h-4 w-4 shrink-0 text-[#c4b5fd]" />}
      <div>{children}</div>
    </div>
  )
}

function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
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

const WAYS = [
  { icon: Code2, title: 'Web editor', body: 'Paste code or drop a file. Results stream in and are saved to the workspace.', href: '/modules/code-reviewer', anchor: '#web' },
  { icon: FolderGit2, title: 'Repository', body: 'Review a GitHub, GitLab or Bitbucket repository by URL, public or private.', href: '/modules/code-reviewer/integrations', anchor: '#repo' },
  { icon: GitPullRequest, title: 'Pull requests', body: 'Every PR is reviewed automatically and the bot comments on GitHub.', href: '/modules/code-reviewer/github', anchor: '#github' },
  { icon: Terminal, title: 'CLI', body: 'lumina: review files or your git changes from the terminal, apply fixes, gate commits.', href: '#cli', anchor: '#cli' },
]

const TOC = [
  ['how', 'How a review works'],
  ['web', 'Review code in the editor'],
  ['repo', 'Review a repository'],
  ['github', 'Automatic pull request reviews'],
  ['notify', 'Slack and Discord notifications'],
  ['roles', 'Workspaces and roles'],
  ['cli', 'Command-line tool'],
  ['limits', 'Limits'],
  ['trouble', 'Troubleshooting'],
] as const

export default function CodeReviewerDocsPage() {
  return (
    <div className="flex-1 overflow-y-auto bg-[var(--ws-surface-0a0a0a)]">
      <div className="relative">
        <div className="lab-grid-bg lab-grid-fade pointer-events-none absolute inset-x-0 top-0 h-[420px] opacity-70" />
        <div className="pointer-events-none absolute left-1/2 top-10 h-64 w-[640px] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,rgba(var(--ws-accent-rgb),0.14),rgba(124,58,237,0.07),transparent)] blur-2xl" />

        <div className="relative mx-auto max-w-3xl px-6 py-10">
          <Link href="/modules/code-reviewer" className="group mb-12 inline-flex items-center gap-2 text-[13px] text-gray-500 transition-colors hover:text-[var(--ws-ink)]">
            <ArrowLeft className="h-3.5 w-3.5 transition-transform group-hover:-translate-x-0.5" />
            Back to Code Reviewer
          </Link>

          {/* Hero */}
          <div className="lab-enter mb-10">
            <SectionTitle index="DOCS">Code Reviewer</SectionTitle>
            <h1 className="text-[44px] leading-[1.04] tracking-[-0.035em] text-[var(--ws-ink)]">
              Code Reviewer <span className="text-[var(--ws-accent-soft)]">docs</span>
            </h1>
            <p className="mt-5 max-w-xl text-[16px] leading-relaxed text-gray-400">
              Find bugs, security holes and performance problems before they ship. Review a snippet, a whole repository, or
              every pull request automatically.
            </p>
          </div>

          {/* Four ways */}
          <div className="lab-enter mb-10 grid grid-cols-1 gap-px overflow-hidden rounded-2xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.06] sm:grid-cols-2" style={{ animationDelay: '100ms' }}>
            {WAYS.map(w => (
              <div key={w.title} className="flex flex-col gap-2 bg-[var(--ws-surface-0b0b0c)] p-5">
                <w.icon className="h-4 w-4 text-[var(--ws-accent-soft)]" strokeWidth={1.75} />
                <h3 className="text-[15px] tracking-tight text-[var(--ws-ink)]">{w.title}</h3>
                <p className="text-[13px] leading-relaxed text-gray-500">{w.body}</p>
                <div className="mt-auto flex gap-4 pt-1 text-[12.5px]">
                  <a href={w.anchor} className="text-gray-400 hover:text-[var(--ws-ink)]">Read how</a>
                  {w.href.startsWith('/') && <Link href={w.href} className="text-[var(--ws-accent-soft)] hover:underline">Open</Link>}
                </div>
              </div>
            ))}
          </div>

          {/* Contents */}
          <nav aria-label="On this page" className="mb-16 rounded-2xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.02] p-5">
            <p className="mb-3 font-mono text-[10.5px] uppercase tracking-[0.16em] text-gray-500">On this page</p>
            <ol className="grid gap-x-6 gap-y-1.5 text-[13.5px] sm:grid-cols-2">
              {TOC.map(([id, label], i) => (
                <li key={id}>
                  <a href={`#${id}`} className="text-gray-400 hover:text-[var(--ws-ink)]">
                    <span className="mr-2 font-mono text-[11px] text-[var(--ws-accent-soft)]">{String(i + 1).padStart(2, '0')}</span>{label}
                  </a>
                </li>
              ))}
            </ol>
          </nav>

          <Section id="how" index="01" title="How a review works">
            <p>
              The editor, repository reviews and pull request reviews all run the same review pipeline on the server:
            </p>
            <ol className="list-decimal space-y-1.5 pl-5 text-gray-300">
              <li><span className="text-[var(--ws-ink)]">Context</span>: gathers the code to review and the files around it.</li>
              <li><span className="text-[var(--ws-ink)]">Review</span>: one model call looks at the code through five lenses: bugs, security, performance, architecture and code quality.</li>
              <li><span className="text-[var(--ws-ink)]">Validate and de-duplicate</span>: drops findings that don&apos;t point at real code and merges ones reported twice.</li>
              <li><span className="text-[var(--ws-ink)]">Report</span>: scores the code and keeps suggested fixes for the serious findings.</li>
            </ol>
            <p>Each finding has a severity, the line it refers to and an explanation. A review also gives you:</p>
            <ul className="list-disc space-y-1.5 pl-5">
              <li><span className="text-gray-200">Fixes</span>: replacement code for critical and high findings, ready to copy.</li>
              <li><span className="text-gray-200">Tests</span>: suggested unit tests for the reviewed code.</li>
              <li><span className="text-gray-200">Summary</span>: what the code does and the main refactoring opportunities.</li>
            </ul>
            <H>Health score</H>
            <p>Every review starts at 100 and loses points per finding, down to a minimum of 0:</p>
            <Table
              head={['Severity', 'Points off', 'Typical example']}
              rows={[
                ['Critical', '−20', 'SQL injection, secrets in code, data loss'],
                ['High', '−10', 'Crash on common input, broken authorization check'],
                ['Medium', '−5', 'Missing error handling, slow query in a loop'],
                ['Low', '−2', 'Unused import, unclear naming'],
              ]}
            />
            <Note>
              Reviews are written by a language model. They catch a lot, but they can miss problems or flag code that is
              fine. Treat them as a careful second reader, not as a guarantee.
            </Note>
          </Section>

          <Section id="web" index="02" title="Review code in the editor">
            <ol className="list-decimal space-y-1.5 pl-5">
              <li>Open <Link href="/modules/code-reviewer" className="text-[var(--ws-accent-soft)] hover:underline">Code Reviewer</Link>.</li>
              <li>Paste code, or drag a file onto the editor (or use Upload).</li>
              <li>Click <span className="text-[var(--ws-ink)]">Run review</span>. Progress shows step by step, then the report opens with Findings, Fixes, Tests and Summary tabs.</li>
            </ol>
            <p>
              Each review is saved in the current workspace and listed under Code Reviewer in the sidebar, so teammates in a
              shared workspace can open it too. Up to 150 KB of code per review.
            </p>
          </Section>

          <Section id="repo" index="03" title="Review a repository">
            <ol className="list-decimal space-y-1.5 pl-5">
              <li>Open <Link href="/modules/code-reviewer/integrations" className="text-[var(--ws-accent-soft)] hover:underline">Git Integrations</Link>.</li>
              <li>Paste an https URL such as <C>https://github.com/owner/repo</C>. GitHub, GitLab and Bitbucket are supported.</li>
              <li>For a private repository, add an access token with read access to its code. The token is used for this one clone and is never stored.</li>
            </ol>
            <p>
              The repository is cloned on the server and the most relevant source files are reviewed. Large repositories are
              reviewed only in part: see <a href="#limits" className="text-[var(--ws-accent-soft)] hover:underline">Limits</a>. For a
              thorough review of a big project, review its pull requests instead, so each change is reviewed while it&apos;s small.
            </p>
            <p>
              Supported languages: Python, JavaScript, TypeScript (including JSX/TSX), Java, C, C++, Go, Rust, Ruby, PHP and C#.
              Dependency, build and generated folders (<C>node_modules</C>, <C>dist</C>, <C>vendor</C>, <C>.next</C>, minified
              and <C>@generated</C> files, and so on) are skipped.
            </p>
          </Section>

          <Section id="github" index="04" title="Automatic pull request reviews">
            <p>
              Connect GitHub once and every pull request in the repositories you choose is reviewed automatically. The bot posts a
              single GitHub review with the health score and all findings, plus comments on the exact lines of critical and high
              findings. Where it can, it includes a one-click <C>suggestion</C> you can commit from GitHub.
            </p>

            <H>1. Create the GitHub App (an admin, once)</H>
            <p>
              Open <Link href="/modules/code-reviewer/github" className="text-[var(--ws-accent-soft)] hover:underline">Code Reviewer → Connect GitHub</Link>.
              If the app isn&apos;t set up yet, a platform admin sees a <span className="text-[var(--ws-ink)]">Set up the GitHub App</span> form:
            </p>
            <ol className="list-decimal space-y-1.5 pl-5">
              <li>Pick a name (it must be unique on GitHub; reviews are posted as <C>name[bot]</C>) and whether your account or an organization owns it.</li>
              <li>Set the webhook URL. On a server, use its public address (it&apos;s filled in for you). On your own computer, click <span className="text-[var(--ws-ink)]">Create a smee.io channel</span>.</li>
              <li>Click <span className="text-[var(--ws-ink)]">Create GitHub App</span>, then confirm on GitHub. You&apos;re sent back and the app is ready; its keys are stored encrypted.</li>
            </ol>
            <p>
              The app asks only for what it needs: read and write access to pull requests (to post reviews), read-only access to code,
              and the pull request event. Admins are the verified emails in <C>ADMIN_EMAILS</C> in <C>backend/.env</C>.
            </p>
            <Note tone="warn">
              <span className="text-[var(--ws-ink)]">Testing on your own computer?</span> GitHub can&apos;t reach <C>localhost</C>, so its events
              go through the smee.io channel. Keep this running in a terminal, or pull requests won&apos;t be reviewed (the PR reviews
              page shows the exact command for your channel):
              <div className="mt-3">
                <CopyBlock code="npx smee-client --url https://smee.io/YOUR_CHANNEL --target http://localhost:8000/api/py/github/webhook" />
              </div>
            </Note>

            <H>2. Connect your repositories (any editor)</H>
            <ol className="list-decimal space-y-1.5 pl-5">
              <li>On the same page click <span className="text-[var(--ws-ink)]">Install on GitHub</span>, choose the account and the repositories, and approve.</li>
              <li>GitHub sends you back and the installation is linked to your <span className="text-gray-200">current workspace</span>. Switch workspace first if it should belong to a team.</li>
              <li>If the app is already installed on that account, use <span className="text-[var(--ws-ink)]">Already installed? Link it</span> instead.</li>
            </ol>
            <p>To change which repositories are reviewed later, use <span className="text-[var(--ws-ink)]">Choose repositories</span> next to the account.</p>

            <H>When a pull request is reviewed</H>
            <Table
              head={['Event', 'What happens']}
              rows={[
                ['Opened, reopened, marked ready', 'A review starts for the latest commit.'],
                ['New push', 'A new review starts; one still running for an older commit is replaced.'],
                ['Closed', 'Reviews still waiting or running are cancelled.'],
                ['Draft', 'Skipped until it is marked ready for review.'],
                ['From a fork', 'Reviewed only if the author is an owner, member or collaborator, so strangers can’t spend your model budget.'],
              ]}
            />
            <p>
              Progress and results appear in the <span className="text-[var(--ws-ink)]">Recent pull request reviews</span> list on the PR reviews
              page, with a link to the review on GitHub.
            </p>
          </Section>

          <Section id="notify" index="05" title="Slack and Discord notifications">
            <p className="flex items-start gap-2">
              <Bell className="mt-1 h-4 w-4 shrink-0 text-[var(--ws-accent-soft)]" />
              <span>
                A workspace owner can post a message to Slack or Discord each time a pull request review is posted. Open{' '}
                <Link href="/modules/settings?tab=notifications" className="text-[var(--ws-accent-soft)] hover:underline">Settings → Notifications</Link>,
                paste an incoming webhook URL, choose the events, then click <span className="text-[var(--ws-ink)]">Send test message</span>.
                The message shows the repository, PR title, health score and findings by severity, and links to the review.
              </span>
            </p>
          </Section>

          <Section id="roles" index="06" title="Workspaces and roles">
            <p className="flex items-start gap-2">
              <Users className="mt-1 h-4 w-4 shrink-0 text-[var(--ws-accent-soft)]" />
              <span>
                Reviews, connected GitHub accounts and notification settings belong to a workspace. Everyone in a team workspace
                sees them. Switch workspace from the menu at the top of the sidebar; invite people in{' '}
                <Link href="/modules/settings?tab=members" className="text-[var(--ws-accent-soft)] hover:underline">Settings → Members</Link>.
              </span>
            </p>
            <Table
              head={['Role', 'Can do']}
              rows={[
                ['Viewer, Reviewer', 'Open past reviews and the PR reviews page.'],
                ['Editor', 'Everything above, plus run reviews and connect GitHub accounts.'],
                ['Owner', 'Everything above, plus disconnect GitHub accounts, manage members and notifications.'],
                ['Platform admin', 'Create the GitHub App for the whole site (set by ADMIN_EMAILS, not per workspace).'],
              ]}
            />
          </Section>

          <Section id="cli" index="07" title="Command-line tool: lumina">
            <p>
              <C>lumina</C> reviews code from your terminal: whole files and folders, or just the changes you are about to
              commit. By default it uses <span className="text-white">your workspace</span>: the same review agents and AI
              model as this page, project rules from <C>.lumina.yml</C>, and every review is saved to your Code Reviewer
              history. With <C>--local</C> it reviews offline with your own Gemini or OpenRouter key instead.
            </p>

            <H>Install and log in</H>
            <p>Needs Node.js 18 or later. From this project&apos;s <C>frontend</C> folder, link the command so it works anywhere:</p>
            <CopyBlock code={`cd frontend\npnpm install\nnpm link`} />
            <p>
              Create a token in{' '}
              <Link href="/modules/settings?tab=tokens" className="text-[var(--ws-accent-soft)] underline decoration-white/20 underline-offset-4">Settings → Access tokens</Link>,
              then log in and paste it. Tokens can only run reviews and read review history.
            </p>
            <CopyBlock code="lumina login" />
            <p>If the API isn&apos;t on this computer, add <C>--server https://your-api-host</C>. In CI, set <C>LUMINA_TOKEN</C> and <C>LUMINA_SERVER</C> instead.</p>

            <H>Commands</H>
            <Table
              head={['Command', 'What it does']}
              rows={[
                [<C key="r">lumina review [paths…]</C>, 'Review files or folders (default: the current folder).'],
                [<C key="d">lumina diff</C>, <span key="d2">Review your uncommitted changes. <C>--staged</C> for staged changes only, <C>--base main</C> for everything on your branch. The reviewer can ask to read whole changed files; Lumina only reads files inside the repository.</span>],
                [<C key="f">lumina fix [paths…]</C>, <span key="f2">Show each suggested fix as a diff and apply it after you say yes (<C>--yes</C> for all, <C>--dry-run</C> to only show). Reuses your last review while the files are unchanged.</span>],
                [<C key="l">lumina login · logout · whoami</C>, 'Connect with a token, revoke it, or see who you are and which model reviews use.'],
                [<C key="i">lumina init</C>, <span key="i2">Create a <C>.lumina.yml</C> with your team&apos;s rules, ignores and failure threshold.</span>],
                [<C key="c">lumina config list · get · set · unset</C>, <span key="c2">Settings: <C>server</C>, <C>app_url</C>, <C>format</C>, <C>fail_on</C>, <C>local.provider</C>, <C>local.model</C>.</span>],
                [<C key="h">lumina history [id]</C>, 'List recent reviews in your workspace, or show one.'],
                [<C key="dr">lumina doctor</C>, 'Check Node, git, the server, your token, your role and the workspace model, and say how to fix each problem.'],
              ]}
            />

            <H>Review options</H>
            <Table
              head={['Flag', 'What it does']}
              rows={[
                [<C key="o">-o, --output &lt;file&gt;</C>, 'Also save the review to a file: .md, .json or .sarif (SARIF works with GitHub code scanning).'],
                [<C key="fm">-f, --format &lt;format&gt;</C>, 'Print as text (default), markdown, json or sarif.'],
                [<C key="on">--only &lt;lenses&gt;</C>, 'Only bug, security, performance, architecture and/or quality findings.'],
                [<C key="fo">--fail-on &lt;severity&gt;</C>, 'Exit with code 1 when a finding is at least critical / high / medium / low. For git hooks and CI.'],
                [<C key="t">--tests &lt;file&gt;</C>, 'Save the suggested unit tests to a file.'],
                [<C key="ns">--no-save</C>, 'Don’t save this review to your workspace history.'],
                [<C key="lo">--local, -m &lt;model&gt;</C>, <span key="lo2">Review offline with <C>GEMINI_API_KEY</C> or <C>OPENROUTER_API_KEY</C> (from the environment or a <C>.env</C> file). Your code goes straight to that provider and nothing is saved.</span>],
              ]}
            />

            <H>Project rules: .lumina.yml</H>
            <CopyBlock language="yaml" code={`include: [.py, .ts, .tsx]
ignore:
  - "**/migrations/**"
fail_on: high          # exit code 1 at high or worse
only: []               # e.g. [bug, security]
rules:
  - Never log secrets, tokens or passwords
  - HTTP handlers must validate their input`} />
            <p>Rules are plain language; violations are reported as findings. Up to 20 rules.</p>

            <H>Use it as a pre-commit hook</H>
            <CopyBlock code={`printf '#!/bin/sh\nlumina diff --staged --fail-on high -q\n' > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit`} />
            <Note>
              Exit codes: <C>0</C> no blocking findings · <C>1</C> a finding reached <C>--fail-on</C> · <C>2</C> an error
              (not logged in, server unreachable, no model…). Reviews are limited to 150 KB, like the editor.
            </Note>
          </Section>

          <Section id="limits" index="08" title="Limits">
            <Table
              head={['Where', 'Limit']}
              rows={[
                ['Editor', 'Up to 150 KB of code per review.'],
                ['Repository', 'Up to 20 files and 150 KB in total; files over 50 KB are skipped; the clone must finish within 60 seconds.'],
                ['Pull request', 'Changed files only: each file’s diff up to 50 KB, 150 KB per review. Removed, binary and generated files are skipped and listed in the review.'],
                ['Pull request', 'Inline comments for critical and high findings only, at most 20 per review.'],
                ['Pull request', 'At most 30 reviews per workspace per hour by default (GITHUB_MAX_REVIEWS_PER_HOUR); extra ones are skipped.'],
              ]}
            />
          </Section>

          <Section id="trouble" index="09" title="Troubleshooting">
            <dl className="space-y-5">
              {([
                ['The PR reviews page says the GitHub App isn’t set up', 'A platform admin has to create it once from that page. If you are the admin and don’t see the form, add your verified email to ADMIN_EMAILS in backend/.env and restart the backend.'],
                ['I opened a pull request and nothing happened', 'Check that the repository is selected for the app on GitHub (Choose repositories), that the PR isn’t a draft, and, on your own computer, that the smee command is running. The app’s Advanced tab on GitHub lists recent webhook deliveries and their responses.'],
                ['The review says “Skipped”', 'The reason is shown under the PR: a draft, a fork from an outside contributor, the hourly limit, or no reviewable changes.'],
                ['A repository review only covered part of the code', 'Repository reviews stop at 20 files or 150 KB. Review a folder of it in the editor, or rely on pull request reviews.'],
                ['“Repositories can only be reviewed from …”', 'Only https URLs on GitHub, GitLab and Bitbucket are accepted. Your administrator can change the list with REPO_REVIEW_HOSTS.'],
                ['A review failed or timed out', 'The model provider was slow or out of quota. Run it again; for pull requests, push a new commit or close and reopen the PR.'],
              ] as const).map(([q, a]) => (
                <div key={q}>
                  <dt className="text-[14.5px] text-[var(--ws-ink)]">{q}</dt>
                  <dd className="mt-1">{a}</dd>
                </div>
              ))}
            </dl>
          </Section>

          {/* Bottom CTA */}
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-[var(--ws-line)]/[0.08] bg-gradient-to-br from-[var(--ws-accent)]/[0.08] via-transparent to-transparent p-6">
            <p className="text-[18px] tracking-tight text-[var(--ws-ink)]">
              Ready to start <span className="text-[var(--ws-accent-soft)]">reviewing?</span>
            </p>
            <div className="flex flex-wrap gap-2">
              <Link href="/modules/code-reviewer/github" className="inline-flex items-center gap-2 rounded-full border border-[var(--ws-line)]/[0.12] px-4 py-2 text-[13.5px] text-gray-200 transition-colors hover:border-[var(--ws-line)]/30 hover:text-[var(--ws-ink)]">
                <GitPullRequest className="h-3.5 w-3.5" /> Connect GitHub
              </Link>
              <Link href="/modules/code-reviewer" className="group inline-flex items-center gap-2 rounded-full bg-[var(--ws-button)] px-5 py-2 text-[13.5px] text-[var(--ws-button-foreground)] transition-all hover:bg-[var(--ws-accent-soft)]">
                Open Code Reviewer
                <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
              </Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
