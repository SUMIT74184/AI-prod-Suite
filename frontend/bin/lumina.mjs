#!/usr/bin/env node
// Lumina — AI code review from your terminal.
//
//   lumina review [paths…]     review files or folders
//   lumina diff                review your uncommitted changes (or --staged / --base main)
//   lumina fix [paths…]        apply suggested fixes, one by one
//   lumina login | logout | whoami
//   lumina init                create .lumina.yml
//   lumina config …            server, defaults
//   lumina history [id]        past reviews in your workspace
//   lumina doctor              check that everything is set up
//
// Reviews run on your Lumina server (your workspace's model, saved to history)
// or offline with --local and your own Gemini / OpenRouter key.
//
// Exit codes: 0 ok · 1 a finding reached --fail-on · 2 error

import * as fs from 'node:fs'
import * as path from 'node:path'
import { Command, Option } from 'commander'
import chalk from 'chalk'
import dotenv from 'dotenv'

import { ApiError, client } from './lumina/api.mjs'
import {
  CONFIG_KEYS, LENSES, PROJECT_FILE, PROJECT_TEMPLATE, ProjectFileError, SEVERITIES, configPath, getKey,
  loadConfig, loadProject, saveConfig, setKey, tokenHint,
} from './lumina/config.mjs'
import { applyFixes } from './lumina/fix.mjs'
import {
  collectFiles, filesToContext, gitDiff, gitRoot, repoName, summariseSkipped, untrackedAsDiff, MAX_TOTAL_BYTES,
} from './lumina/files.mjs'
import { localKeys, pickLocal } from './lumina/local.mjs'
import { FORMATS, filterFindings, formatFromFilename, renderText, shouldFail } from './lumina/render.mjs'
import { chooseEngine, loadLastReview, runReview, saveLastReview } from './lumina/review.mjs'
import { askHidden, bad, choose, ok, openBrowser, readStdin, spinner, warn } from './lumina/ui.mjs'

dotenv.config({ quiet: true })          // GEMINI_API_KEY etc. from a .env in the current folder

const VERSION = '3.0.0'
const EXIT_FINDINGS = 1
const EXIT_ERROR = 2

class CliError extends Error {
  constructor(message, hint = '') {
    super(message)
    this.hint = hint
  }
}

function fail(err) {
  const hint = err.hint ? `\n  ${chalk.gray(err.hint)}` : ''
  const prefix = err instanceof ApiError && err.status ? ` (HTTP ${err.status})` : ''
  console.error(`${chalk.red('✗')} ${err.message}${prefix}${hint}`)
  process.exit(EXIT_ERROR)
}

const run = fn => async (...args) => {
  try {
    await fn(...args)
  } catch (err) {
    if (err instanceof ProjectFileError) fail(new CliError(err.message, `Fix ${PROJECT_FILE} or run \`lumina doctor\`.`))
    fail(err)
  }
}

function list(value) {
  return value.split(',').map(s => s.trim().toLowerCase()).filter(Boolean)
}

function checkOnly(only) {
  const badOnes = only.filter(o => !LENSES.includes(o))
  if (badOnes.length) throw new CliError(`Unknown --only value(s): ${badOnes.join(', ')}`, `Use: ${LENSES.join(', ')}`)
  return only
}

function projectRoot(project) {
  return project.root || gitRoot() || process.cwd()
}

// ---------------------------------------------------------------------------
// Shared review options and output
// ---------------------------------------------------------------------------

function reviewOptions(cmd) {
  return cmd
    .option('--local', 'review offline with your own GEMINI_API_KEY / OPENROUTER_API_KEY')
    .option('-m, --model <name>', 'model for --local reviews')
    .option('-o, --output <file>', 'also save the review to a file (.md, .json or .sarif)')
    .addOption(new Option('-f, --format <format>', 'output format').choices(Object.keys(FORMATS)))
    .option('--only <lenses>', `only these kinds of findings: ${LENSES.join(',')}`, list)
    .addOption(new Option('--fail-on <severity>', 'exit with code 1 if a finding is at least this severe')
      .choices([...SEVERITIES, 'none']))
    .option('--tests <file>', 'save the suggested unit tests to a file')
    .option('--no-save', "don't save this review to your workspace history")
    .option('-q, --quiet', 'no progress messages')
}

async function reviewAndReport({ opts, config, project, input, source, subject, repo, root, files, notes = [] }) {
  const engine = chooseEngine(config, opts)
  if (engine.error) throw new CliError(engine.error)
  if (engine.note) notes.push(engine.note)

  const only = checkOnly(opts.only || project.only || [])
  const failOn = opts.failOn || project.fail_on || config.fail_on || 'none'
  const spin = spinner(opts.quiet)
  const started = Date.now()
  let out
  try {
    out = await runReview({
      config, engine, input, source, repo, rules: project.rules, root, save: opts.save !== false,
      title: undefined, onProgress: t => spin.update(t),
    })
  } finally {
    spin.stop()
  }
  saveLastReview(root, files, out.result)

  const result = filterFindings(out.result, only)
  if (only.length) notes.push(`Showing only: ${only.join(', ')}`)
  if (out.conversationId) notes.push(`Saved to your workspace: ${config.app_url}/modules/code-reviewer?sessionId=${out.conversationId}`)
  notes.push(`Took ${((Date.now() - started) / 1000).toFixed(1)}s`)
  const meta = { subject, engine: out.engineLabel, notes, conversationId: out.conversationId }

  const format = opts.format || config.format || 'text'
  const toTerminal = format === 'text' ? renderText(result, meta) : FORMATS[format](result, meta)
  process.stdout.write(toTerminal.endsWith('\n') ? toTerminal : toTerminal + '\n')

  if (opts.output) {
    const fileFormat = opts.format && opts.format !== 'text' ? opts.format : formatFromFilename(opts.output) || 'markdown'
    fs.writeFileSync(opts.output, FORMATS[fileFormat](result, { ...meta, notes: [] }))
    console.error(ok(`Saved ${fileFormat} review to ${opts.output}`))
  }
  if (opts.tests) {
    if (result.generated_tests) {
      fs.writeFileSync(opts.tests, result.generated_tests.trimEnd() + '\n')
      console.error(ok(`Saved suggested tests to ${opts.tests}`))
    } else console.error(warn('The review did not suggest any tests.'))
  }
  if (shouldFail(result, failOn)) {
    console.error(chalk.red(`Failing: found ${failOn} or worse issues (fail_on: ${failOn}).`))
    process.exit(EXIT_FINDINGS)
  }
}

// ---------------------------------------------------------------------------
// Program
// ---------------------------------------------------------------------------

const program = new Command()
program
  .name('lumina')
  .description('Lumina — AI code review from your terminal')
  .version(VERSION, '-v, --version')
  .showSuggestionAfterError()
  .addHelpText('after', `
Examples:
  $ lumina login                       connect to your Lumina workspace
  $ lumina review src/                 review a folder
  $ lumina diff --staged --fail-on high  review staged changes (good for a pre-commit hook)
  $ lumina review app.py --local       review offline with your own Gemini key
  $ lumina fix                         apply the fixes from your last review

Reviews run on your Lumina server by default. Docs: the Code Reviewer docs page in the web app.`)

// review --------------------------------------------------------------------
reviewOptions(program.command('review')
  .description('review files or folders (default: the current folder)')
  .argument('[paths...]', 'files or folders to review', ['.']))
  .action(run(async (paths, opts) => {
    const config = loadConfig()
    const project = loadProject(process.cwd())
    const root = projectRoot(project)
    const { files, skipped, total } = collectFiles(paths, { root, include: project.include, ignore: project.ignore })
    if (!files.length) {
      const why = summariseSkipped(skipped)
      throw new CliError('No files to review.', why.length ? `Skipped: ${why.join(', ')}.` : 'Check the paths and the include list in .lumina.yml.')
    }
    const notes = []
    const why = summariseSkipped(skipped)
    if (why.length) notes.push(`Skipped ${why.join(', ')}.`)
    if (skipped.over_total_limit.length) notes.push(`Reviews are limited to ${MAX_TOTAL_BYTES / 1000} KB; review the rest separately.`)
    const repo = repoName(root)
    const subject = files.length === 1 ? files[0].rel : `${repo} · ${files.length} files (${Math.round(total / 1000)} KB)`
    await reviewAndReport({ opts, config, project, input: filesToContext(files), source: 'files', subject, repo, root,
      files, notes })
  }))

// diff ----------------------------------------------------------------------
reviewOptions(program.command('diff')
  .description('review your uncommitted changes')
  .option('--staged', 'only staged changes')
  .option('--base <ref>', 'everything on this branch since it left <ref> (e.g. main)')
  .option('--no-untracked', "don't include new files that aren't added to git yet"))
  .action(run(async opts => {
    const config = loadConfig()
    const root = gitRoot()
    if (!root) throw new CliError('Not inside a git repository.', 'Use `lumina review <paths>` to review files instead.')
    const project = loadProject(process.cwd())
    let diff = gitDiff({ root, staged: opts.staged, base: opts.base })
    if (!opts.staged && !opts.base && opts.untracked !== false) diff += untrackedAsDiff(root, project.include, project.ignore)
    if (!diff.trim()) {
      console.error(ok(opts.staged ? 'No staged changes to review.' : 'No changes to review.'))
      return
    }
    if (Buffer.byteLength(diff) > MAX_TOTAL_BYTES) {
      throw new CliError(`The diff is ${Math.round(Buffer.byteLength(diff) / 1000)} KB; the limit is ${MAX_TOTAL_BYTES / 1000} KB.`,
        'Review in smaller steps, e.g. `lumina diff --staged` after staging part of the work.')
    }
    const changed = [...diff.matchAll(/^\+\+\+ b\/(.+)$/gm)].map(m => m[1])
    const files = changed.filter(rel => fs.existsSync(path.join(root, rel)))
      .map(rel => ({ rel, content: fs.readFileSync(path.join(root, rel), 'utf8') }))
    const repo = repoName(root)
    const what = opts.staged ? 'staged changes' : opts.base ? `changes since ${opts.base}` : 'uncommitted changes'
    const subject = `${repo} · ${what} (${changed.length} file${changed.length === 1 ? '' : 's'})`
    await reviewAndReport({ opts, config, project, input: diff, source: 'diff', subject, repo, root, files })
  }))

// fix -----------------------------------------------------------------------
program.command('fix')
  .description('apply suggested fixes (reuses your last review if the files are unchanged)')
  .argument('[paths...]', 'files or folders', ['.'])
  .option('-y, --yes', 'apply every fix without asking')
  .option('--dry-run', 'show the fixes without changing files')
  .option('--fresh', 'review again instead of reusing the last review')
  .option('--local', 'review offline with your own key')
  .option('-m, --model <name>', 'model for --local reviews')
  .option('--no-save', "don't save the review to your workspace history")
  .action(run(async (paths, opts) => {
    const config = loadConfig()
    const project = loadProject(process.cwd())
    const root = projectRoot(project)
    const { files } = collectFiles(paths, { root, include: project.include, ignore: project.ignore })
    if (!files.length) throw new CliError('No files to fix.')
    const rels = new Set(files.map(f => f.rel))

    let result = opts.fresh ? null : loadLastReview(root, [...rels])
    if (result) console.error(chalk.gray('Using your last review (the files have not changed since).'))
    else {
      const engine = chooseEngine(config, opts)
      if (engine.error) throw new CliError(engine.error)
      const spin = spinner()
      try {
        const out = await runReview({ config, engine, input: filesToContext(files), source: 'files', repo: repoName(root),
          rules: project.rules, root, save: opts.save !== false, onProgress: t => spin.update(t) })
        result = out.result
      } finally {
        spin.stop()
      }
      saveLastReview(root, files, result)
    }

    // Match each fix to a file in scope (the model may give a path relative to a subfolder)
    const byBase = new Map()
    for (const rel of rels) byBase.set(path.basename(rel), byBase.has(path.basename(rel)) ? null : rel)
    const fixes = result.fixes.map(fx => ({ ...fx, file_path: rels.has(fx.file_path) ? fx.file_path : byBase.get(path.basename(fx.file_path || '')) || '' }))
      .filter(fx => fx.file_path)
    if (!fixes.length) {
      console.log(ok(result.findings.length ? 'No automatic fixes for these findings (fixes are suggested for critical and high issues).' : 'No issues found — nothing to fix.'))
      return
    }
    console.log(chalk.bold(`${fixes.length} suggested fix${fixes.length === 1 ? '' : 'es'}`))
    const summary = await applyFixes(fixes, { root, findings: result.findings, yes: opts.yes, dryRun: opts.dryRun,
      ask: q => choose(q, 'ynaq', 'n') })
    console.log('')
    console.log(`${chalk.green(`${summary.applied} applied`)} · ${summary.skipped} skipped${summary.failed.length ? ` · ${chalk.yellow(`${summary.failed.length} could not be applied`)}` : ''}`)
    for (const f of summary.failed) console.log(chalk.yellow(`  ! ${f.file}: ${f.reason}`))
    if (summary.applied) console.log(chalk.gray('Review the changes with `git diff` before committing.'))
  }))

// login / logout / whoami ---------------------------------------------------
program.command('login')
  .description('connect to your Lumina workspace with an access token')
  .option('--server <url>', 'Lumina API server', undefined)
  .option('--app-url <url>', 'Lumina web app (where tokens are created)')
  .option('--with-token', 'read the token from standard input (for scripts)')
  .option('--no-browser', "don't open the browser")
  .action(run(async opts => {
    const current = loadConfig()
    const server = (opts.server || current.server).replace(/\/+$/, '')
    const appUrl = (opts.appUrl || current.app_url).replace(/\/+$/, '')
    for (const [k, v] of [['server', server], ['app_url', appUrl]]) {
      const valid = CONFIG_KEYS[k](v)
      if (valid !== true) throw new CliError(`${k} ${valid}`)
    }
    await client({ server }).health().catch(err => { throw new CliError(err.message, err.hint) })

    let token
    if (opts.withToken) token = await readStdin()
    else {
      const url = `${appUrl}/modules/settings?tab=tokens`
      console.error(`Create an access token in Lumina: ${chalk.cyan(url)}`)
      if (opts.browser !== false && process.stdout.isTTY) openBrowser(url)
      token = await askHidden('Paste the token (input is hidden): ')
    }
    if (!/^lum_[A-Za-z0-9_-]{20,}$/.test(token || '')) {
      throw new CliError('That does not look like a Lumina token (they start with lum_).')
    }
    const status = await client({ server, token }).status()
    saveConfig({ server, app_url: appUrl, token })
    console.log(ok(`Logged in as ${chalk.bold(status.name || status.email || status.user_id)} (${status.role})`))
    if (!status.can_review) console.log(warn('Your role can view history but not run reviews (that needs editor).'))
    console.log(status.model ? ok(`Reviews will use: ${status.model}`) : warn(status.model_error || 'No model configured.'))
    console.log(chalk.gray(`Token saved to ${configPath()}`))
  }))

program.command('logout')
  .description('remove your token from this computer and revoke it')
  .option('--keep-token', "only forget it here; don't revoke it on the server")
  .action(run(async opts => {
    const config = loadConfig()
    if (!config.token) {
      console.log(ok('You are not logged in.'))
      return
    }
    if (config.tokenFromEnv) console.error(warn('LUMINA_TOKEN is set in your environment; unset it as well.'))
    if (!opts.keepToken) {
      try {
        await client(config).revokeCurrent()
        console.log(ok('Token revoked.'))
      } catch (err) {
        console.error(warn(`Could not revoke the token on the server (${err.message}). Revoke it in Settings → Access tokens.`))
      }
    }
    saveConfig({ token: undefined })
    console.log(ok('Logged out.'))
  }))

program.command('whoami')
  .description('show who you are logged in as and which model reviews use')
  .action(run(async () => {
    const config = loadConfig()
    if (!config.token) throw new CliError('You are not logged in.', 'Run `lumina login`.')
    const api = client(config)
    const [status, ws] = await Promise.all([api.status(), api.workspace().catch(() => null)])
    console.log(`${chalk.bold(status.name || status.email || status.user_id)}${status.email && status.name ? chalk.gray(` <${status.email}>`) : ''}`)
    console.log(`Workspace  ${ws?.name || status.workspace_id} ${chalk.gray(`(${status.role})`)}`)
    console.log(`Model      ${status.model || chalk.yellow(status.model_error || 'not configured')}`)
    console.log(`Server     ${config.server}`)
    console.log(`Token      ${tokenHint(config.token)}${config.tokenFromEnv ? chalk.gray(' (from LUMINA_TOKEN)') : ''}`)
  }))

// init ----------------------------------------------------------------------
program.command('init')
  .description(`create a ${PROJECT_FILE} for this project`)
  .option('--force', 'overwrite an existing file')
  .action(run(async opts => {
    const dir = gitRoot() || process.cwd()
    const file = path.join(dir, PROJECT_FILE)
    if (fs.existsSync(file) && !opts.force) throw new CliError(`${file} already exists.`, 'Use --force to overwrite it.')
    fs.writeFileSync(file, PROJECT_TEMPLATE)
    console.log(ok(`Created ${path.relative(process.cwd(), file) || file}`))
    console.log(chalk.gray('Add your team rules under "rules:" — Lumina reports violations as findings.'))
  }))

// config --------------------------------------------------------------------
const configCmd = program.command('config').description('show or change settings')
configCmd.command('list').description('show all settings').action(run(async () => {
  const c = loadConfig()
  const rows = [['server', c.server], ['app_url', c.app_url], ['token', tokenHint(c.token)],
    ['format', c.format || 'text'], ['fail_on', c.fail_on || 'none'],
    ['local.provider', c.local.provider], ['local.model', c.local.model || '(default)']]
  for (const [k, v] of rows) console.log(`${k.padEnd(15)} ${v}`)
  console.log(chalk.gray(`\n${configPath()}`))
}))
configCmd.command('get').argument('<key>').description('show one setting').action(run(async key => {
  if (!CONFIG_KEYS[key]) throw new CliError(`Unknown setting "${key}".`, `Settings: ${Object.keys(CONFIG_KEYS).join(', ')}`)
  const v = getKey(loadConfig(), key)
  console.log(v ?? '')
}))
configCmd.command('set').argument('<key>').argument('<value>').description('change a setting').action(run(async (key, value) => {
  const check = CONFIG_KEYS[key]
  if (!check) throw new CliError(`Unknown setting "${key}".`, `Settings: ${Object.keys(CONFIG_KEYS).join(', ')}`)
  const valid = check(value)
  if (valid !== true) throw new CliError(`${key} ${valid}`)
  let raw = {}
  try { raw = JSON.parse(fs.readFileSync(configPath(), 'utf8')) } catch { raw = {} }
  saveConfig(setKey(raw, key, value.replace(/\/+$/, '')))
  console.log(ok(`${key} = ${value}`))
}))
configCmd.command('unset').argument('<key>').description('reset a setting to its default').action(run(async key => {
  if (!CONFIG_KEYS[key]) throw new CliError(`Unknown setting "${key}".`)
  let raw = {}
  try { raw = JSON.parse(fs.readFileSync(configPath(), 'utf8')) } catch { raw = {} }
  saveConfig(setKey(raw, key, undefined))
  console.log(ok(`${key} reset`))
}))

// history -------------------------------------------------------------------
program.command('history')
  .description('list past reviews in your workspace, or show one')
  .argument('[id]', 'a review id from the list')
  .option('-n, --limit <n>', 'how many to list', '15')
  .addOption(new Option('-f, --format <format>', 'output format').choices(Object.keys(FORMATS)))
  .action(run(async (id, opts) => {
    const config = loadConfig()
    if (!config.token) throw new CliError('You are not logged in.', 'Run `lumina login`.')
    const api = client(config)
    if (!id) {
      const items = await api.history(Number(opts.limit) || 15)
      if (opts.format === 'json') return console.log(JSON.stringify(items, null, 2))
      if (!items.length) return console.log('No reviews yet.')
      for (const it of items) {
        const when = it.created_at ? new Date(it.created_at).toLocaleString() : ''
        console.log(`${chalk.cyan(it.id)}  ${chalk.gray(when.padEnd(22))} ${it.title}`)
      }
      console.log(chalk.gray('\nShow one with: lumina history <id>'))
      return
    }
    const item = await api.historyItem(id)
    const r = item.result || {}
    const result = { findings: r.findings || [], fixes: r.fixes || [], health_score: r.health_score ?? 100,
      explanation: r.explanation || '', refactoring: r.refactoring || [], generated_tests: r.generated_tests || '' }
    const meta = { subject: item.title, engine: new Date(item.created_at).toLocaleString(), notes:
      [`Open in the web app: ${config.app_url}/modules/code-reviewer?sessionId=${item.id}`] }
    console.log(FORMATS[opts.format || 'text'](result, meta))
  }))

// doctor --------------------------------------------------------------------
program.command('doctor')
  .description('check your setup and say how to fix problems')
  .action(run(async () => {
    let problems = 0
    const line = (good, text, hint) => {
      if (good === true) console.log(ok(text))
      else if (good === 'warn') console.log(warn(text) + (hint ? chalk.gray(`\n    ${hint}`) : ''))
      else { problems++; console.log(bad(text) + (hint ? chalk.gray(`\n    ${hint}`) : '')) }
    }
    const major = Number(process.versions.node.split('.')[0])
    line(major >= 18 || 'x', `Node.js ${process.versions.node}`, major >= 18 ? '' : 'Lumina needs Node.js 18 or later.')
    const root = gitRoot()
    line(root ? true : 'warn', root ? `git repository: ${root}` : 'Not in a git repository', root ? '' : '`lumina diff` needs git; `lumina review` works anywhere.')

    try {
      const project = loadProject(process.cwd())
      line(project.file ? true : 'warn', project.file ? `${PROJECT_FILE}: ${project.rules.length} rule(s), fail_on ${project.fail_on || 'none'}` : `No ${PROJECT_FILE}`, project.file ? '' : 'Optional: `lumina init` adds project rules and ignores.')
    } catch (err) {
      line('x', err.message, `Fix the file or delete it.`)
    }

    const config = loadConfig()
    if (fs.existsSync(configPath()) && process.platform !== 'win32') {
      const mode = fs.statSync(configPath()).mode & 0o777
      line(mode & 0o077 ? 'x' : true, `Config file ${configPath()}`, mode & 0o077 ? `Others can read it; run: chmod 600 "${configPath()}"` : '')
    }

    const api = client(config, { timeoutMs: 10_000 })
    let reachable = false
    try {
      await api.health()
      reachable = true
      line(true, `Server reachable: ${config.server}`)
    } catch (err) {
      line(config.token ? 'x' : 'warn', `Server not reachable: ${config.server}`, err.hint || err.message)
    }
    if (!config.token) line('warn', 'Not logged in', 'Run `lumina login` to review with your workspace (or use --local).')
    else if (reachable) {
      try {
        const s = await api.status()
        line(true, `Logged in as ${s.name || s.email || s.user_id} (${s.role})`)
        line(s.can_review || 'x', s.can_review ? 'Your role can run reviews' : 'Your role cannot run reviews', s.can_review ? '' : 'Ask a workspace owner for the editor role.')
        line(s.model ? true : 'x', s.model ? `Workspace model: ${s.model}` : 'No model for reviews', s.model_error || '')
      } catch (err) {
        line('x', `Token check failed: ${err.message}`, err.hint)
      }
    }
    const keys = localKeys()
    const local = pickLocal(config)
    line(local.error ? 'warn' : true, local.error ? 'No key for --local reviews' : `--local reviews use ${local.provider} · ${local.model}`,
      local.error ? 'Optional: set GEMINI_API_KEY or OPENROUTER_API_KEY to review offline.' : '')
    if (keys.gemini && keys.openrouter) line(true, 'Both Gemini and OpenRouter keys found')
    if (!config.token && local.error) {
      line('x', 'No way to run reviews yet', 'Run `lumina login` (recommended), or set GEMINI_API_KEY to review with --local.')
    }

    console.log('')
    console.log(problems ? chalk.red(`${problems} problem${problems === 1 ? '' : 's'} found.`) : chalk.green('Everything looks good.'))
    process.exit(problems ? EXIT_ERROR : 0)
  }))

program.parseAsync().catch(fail)
