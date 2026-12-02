// Where Lumina keeps its settings, and the project's .lumina.yml.
//
//   ~/.config/lumina/config.json   server, token, defaults (readable only by you)
//   LUMINA_TOKEN / LUMINA_SERVER   override the file (handy in CI)
//   .lumina.yml                    per-project rules, ignores and thresholds

import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import YAML from 'yaml'

export const DEFAULT_SERVER = 'http://localhost:8000'
export const DEFAULT_APP_URL = 'http://localhost:3000'
export const SEVERITIES = ['critical', 'high', 'medium', 'low']
export const LENSES = ['bug', 'security', 'performance', 'architecture', 'quality']

// Keys `lumina config` may read and write, with a check for each value
export const CONFIG_KEYS = {
  server: v => /^https?:\/\/[^\s]+$/.test(v) || 'must be an http(s) URL',
  app_url: v => /^https?:\/\/[^\s]+$/.test(v) || 'must be an http(s) URL',
  format: v => ['text', 'markdown', 'json', 'sarif'].includes(v) || 'one of text, markdown, json, sarif',
  fail_on: v => [...SEVERITIES, 'none'].includes(v) || `one of ${[...SEVERITIES, 'none'].join(', ')}`,
  'local.provider': v => ['gemini', 'openrouter'].includes(v) || 'gemini or openrouter',
  'local.model': v => v.length > 0 || 'must not be empty',
}

export function configDir() {
  const base = process.env.XDG_CONFIG_HOME || path.join(os.homedir(), '.config')
  return path.join(base, 'lumina')
}

export function configPath() {
  return process.env.LUMINA_CONFIG || path.join(configDir(), 'config.json')
}

export function loadConfig() {
  let data = {}
  try {
    data = JSON.parse(fs.readFileSync(configPath(), 'utf8'))
  } catch {
    data = {}
  }
  return {
    ...data,
    server: (process.env.LUMINA_SERVER || data.server || DEFAULT_SERVER).replace(/\/+$/, ''),
    app_url: (process.env.LUMINA_APP_URL || data.app_url || DEFAULT_APP_URL).replace(/\/+$/, ''),
    token: process.env.LUMINA_TOKEN || data.token || '',
    tokenFromEnv: Boolean(process.env.LUMINA_TOKEN),
    local: { provider: 'gemini', model: '', ...(data.local || {}) },
  }
}

/** Write the config file with owner-only permissions (it holds the access token). */
export function saveConfig(patch) {
  let data = {}
  try {
    data = JSON.parse(fs.readFileSync(configPath(), 'utf8'))
  } catch {
    data = {}
  }
  const next = { ...data, ...patch }
  for (const [k, v] of Object.entries(next)) if (v === undefined) delete next[k]
  fs.mkdirSync(path.dirname(configPath()), { recursive: true, mode: 0o700 })
  fs.writeFileSync(configPath(), JSON.stringify(next, null, 2) + '\n', { mode: 0o600 })
  fs.chmodSync(configPath(), 0o600)
  return next
}

export function getKey(obj, key) {
  return key.split('.').reduce((o, k) => (o == null ? undefined : o[k]), obj)
}

export function setKey(obj, key, value) {
  const parts = key.split('.')
  const last = parts.pop()
  let cur = obj
  for (const p of parts) cur = cur[p] = { ...(cur[p] || {}) }
  if (value === undefined) delete cur[last]
  else cur[last] = value
  return obj
}

export function tokenHint(token) {
  return token ? `${token.slice(0, 8)}…${token.slice(-4)}` : '(none)'
}

// ---------------------------------------------------------------------------
// .lumina.yml
// ---------------------------------------------------------------------------

export const PROJECT_FILE = '.lumina.yml'

export const PROJECT_TEMPLATE = `# Lumina code review settings for this project.
# Docs: lumina --help, or the Code Reviewer docs page in the web app.

# File types to review (folder reviews).
include: [.py, .js, .ts, .tsx, .jsx, .mjs, .go, .rs, .java, .rb, .php, .cs, .c, .cpp, .h]

# Paths to skip, as globs relative to this file. node_modules, .git, dist, build,
# venv and other generated folders are always skipped.
ignore:
  - "**/migrations/**"
  - "**/*.min.js"

# Exit with an error when a finding is at least this severe: critical, high, medium, low or none.
# Useful in git hooks and CI.
fail_on: high

# Only report these kinds of findings (leave empty for all):
# bug, security, performance, architecture, quality
only: []

# Your team's own rules, in plain language. Lumina reports violations as findings.
rules:
  # - Never log secrets, tokens or passwords
  # - HTTP handlers must validate their input before using it
`

/** Find .lumina.yml in `start` or a parent folder (stopping at the git root or filesystem root). */
export function findProjectFile(start) {
  let dir = path.resolve(start)
  while (true) {
    const candidate = path.join(dir, PROJECT_FILE)
    if (fs.existsSync(candidate)) return candidate
    if (fs.existsSync(path.join(dir, '.git'))) return null
    const parent = path.dirname(dir)
    if (parent === dir) return null
    dir = parent
  }
}

export class ProjectFileError extends Error {}

/** Parse and check .lumina.yml. Returns defaults when there is no file. */
export function loadProject(start) {
  const file = findProjectFile(start)
  const empty = { file: null, root: null, include: null, ignore: [], fail_on: null, only: [], rules: [] }
  if (!file) return empty
  let raw
  try {
    raw = YAML.parse(fs.readFileSync(file, 'utf8')) ?? {}
  } catch (err) {
    throw new ProjectFileError(`${file}: not valid YAML (${err.message.split('\n')[0]})`)
  }
  if (typeof raw !== 'object' || Array.isArray(raw)) throw new ProjectFileError(`${file}: expected key: value settings`)
  const list = (key) => {
    const v = raw[key]
    if (v == null) return []
    if (!Array.isArray(v)) throw new ProjectFileError(`${file}: "${key}" must be a list`)
    return v.filter(x => x != null && String(x).trim()).map(x => String(x).trim())
  }
  const include = raw.include == null ? null : list('include').map(e => (e.startsWith('.') ? e : `.${e}`).toLowerCase())
  const only = list('only').map(s => s.toLowerCase())
  const bad = only.filter(o => !LENSES.includes(o))
  if (bad.length) throw new ProjectFileError(`${file}: unknown "only" value(s): ${bad.join(', ')} (use ${LENSES.join(', ')})`)
  const failOn = raw.fail_on == null ? null : String(raw.fail_on).toLowerCase()
  if (failOn && ![...SEVERITIES, 'none'].includes(failOn)) {
    throw new ProjectFileError(`${file}: fail_on must be one of ${[...SEVERITIES, 'none'].join(', ')}`)
  }
  const rules = list('rules')
  if (rules.length > 20) throw new ProjectFileError(`${file}: at most 20 rules (found ${rules.length})`)
  return { file, root: path.dirname(file), include, ignore: list('ignore'), fail_on: failOn, only, rules }
}
