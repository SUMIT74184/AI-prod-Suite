// Choosing which local files to review, and reading files safely when the
// server asks for them during a diff review.

import { execFileSync } from 'node:child_process'
import * as fs from 'node:fs'
import * as path from 'node:path'

export const DEFAULT_EXTENSIONS = ['.py', '.js', '.ts', '.jsx', '.tsx', '.mjs', '.cjs', '.java', '.c', '.cpp', '.h',
  '.hpp', '.go', '.rs', '.rb', '.php', '.cs', '.kt', '.swift', '.scala', '.sql', '.sh']
export const ALWAYS_SKIP_DIRS = new Set(['.git', 'node_modules', '.next', '.nuxt', 'dist', 'build', 'out', 'target',
  'vendor', 'venv', '.venv', 'env', '__pycache__', 'coverage', 'site-packages', '.turbo', '.cache', '.lumina'])
export const MAX_FILE_BYTES = 50_000          // same limits as the server
export const MAX_TOTAL_BYTES = 150_000

/** Glob (with ** and *) → RegExp, matched against a /-separated relative path. */
export function globToRegExp(glob) {
  let g = glob.replace(/\\/g, '/').replace(/^\.\//, '')
  if (g.endsWith('/')) g += '**'
  let re = ''
  for (let i = 0; i < g.length; i++) {
    const c = g[i]
    if (c === '*') {
      if (g[i + 1] === '*') {
        const slash = g[i + 2] === '/'
        re += slash ? '(?:.*/)?' : '.*'
        i += slash ? 2 : 1
      } else re += '[^/]*'
    } else if (c === '?') re += '[^/]'
    else re += c.replace(/[.+^${}()|[\]\\]/g, '\\$&')
  }
  // A pattern without a slash matches the name at any depth, like .gitignore
  return new RegExp(g.includes('/') ? `^${re}$` : `(^|/)${re}$`)
}

function isGenerated(rel, content) {
  if (/\.min\.(js|css)$|\.lock$|package-lock\.json$|pnpm-lock\.yaml$|\.pb\.go$|_pb2\.py$/.test(rel)) return true
  const head = content.slice(0, 600).toLowerCase()
  return head.includes('@generated') || head.includes('do not edit') || head.includes('auto-generated')
}

/**
 * Collect reviewable files from the given paths (files or folders).
 * Returns { files: [{ abs, rel, content, bytes }], skipped: { reason: [rel…] } }.
 *
 * @param {string[]} inputs
 * @param {{ root: string, include?: string[] | null, ignore?: string[], maxFileBytes?: number,
 *           maxTotalBytes?: number }} options
 */
export function collectFiles(inputs, { root, include, ignore = [], maxFileBytes = MAX_FILE_BYTES,
                                       maxTotalBytes = MAX_TOTAL_BYTES } = {}) {
  const exts = new Set((include && include.length ? include : DEFAULT_EXTENSIONS).map(e => e.toLowerCase()))
  const ignoreRes = ignore.map(globToRegExp)
  const files = []
  const skipped = { ignored: [], too_large: [], over_total_limit: [], generated: [], unreadable: [], binary: [] }
  let total = 0
  const seen = new Set()

  const relOf = abs => path.relative(root, abs).split(path.sep).join('/')
  const consider = (abs, explicit) => {
    const real = fs.realpathSync(abs)
    if (seen.has(real)) return
    seen.add(real)
    const rel = relOf(abs)
    if (ignoreRes.some(r => r.test(rel))) return skipped.ignored.push(rel)
    if (!explicit && !exts.has(path.extname(abs).toLowerCase())) return
    const bytes = fs.statSync(abs).size
    if (bytes > maxFileBytes) return skipped.too_large.push(rel)
    if (total + bytes > maxTotalBytes) return skipped.over_total_limit.push(rel)
    let content
    try {
      const buf = fs.readFileSync(abs)
      if (buf.includes(0)) return skipped.binary.push(rel)
      content = buf.toString('utf8')
    } catch {
      return skipped.unreadable.push(rel)
    }
    if (!content.trim()) return
    if (!explicit && isGenerated(rel, content)) return skipped.generated.push(rel)
    files.push({ abs, rel, content, bytes })
    total += bytes
  }

  const walk = dir => {
    const entries = fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))
    for (const e of entries) {
      const abs = path.join(dir, e.name)
      if (e.isSymbolicLink()) continue                       // never follow links out of the project
      if (e.isDirectory()) {
        if (ALWAYS_SKIP_DIRS.has(e.name) || (e.name.startsWith('.') && e.name !== '.github')) continue
        if (ignoreRes.some(r => r.test(relOf(abs) + '/'))) { skipped.ignored.push(relOf(abs) + '/'); continue }
        walk(abs)
      } else if (e.isFile()) consider(abs, false)
    }
  }

  for (const input of inputs) {
    const abs = path.resolve(input)
    if (!fs.existsSync(abs)) throw new Error(`Not found: ${input}`)
    const st = fs.statSync(abs)
    if (st.isDirectory()) walk(abs)
    else if (st.isFile()) consider(abs, true)
  }
  return { files, skipped, total }
}

/** The review input for files: the same "--- FILE: path ---" blocks the server uses for repositories. */
export function filesToContext(files) {
  return files.map(f => `--- FILE: ${f.rel} ---\n${f.content}${f.content.endsWith('\n') ? '' : '\n'}`).join('\n')
}

export function summariseSkipped(skipped) {
  const labels = { ignored: 'ignored by .lumina.yml', too_large: `over ${MAX_FILE_BYTES / 1000} KB`,
    over_total_limit: `past the ${MAX_TOTAL_BYTES / 1000} KB total limit`, generated: 'generated',
    unreadable: 'unreadable', binary: 'binary' }
  return Object.entries(skipped).filter(([, v]) => v.length).map(([k, v]) => `${v.length} ${labels[k]}`)
}

// ---------------------------------------------------------------------------
// git
// ---------------------------------------------------------------------------

export function git(args, cwd = process.cwd()) {
  return execFileSync('git', args, { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 20 * 1024 * 1024 })
}

export function gitRoot(cwd = process.cwd()) {
  try {
    return git(['rev-parse', '--show-toplevel'], cwd).trim()
  } catch {
    return null
  }
}

export function repoName(root) {
  try {
    const url = git(['remote', 'get-url', 'origin'], root).trim()
    const m = /([^/:]+?)(\.git)?$/.exec(url)
    if (m) return m[1]
  } catch {
    // no remote
  }
  return path.basename(root)
}

/** The diff to review: uncommitted changes, staged changes, or everything since `base`. */
export function gitDiff({ root, staged, base }) {
  const args = ['diff', '--no-color', '--no-ext-diff', '-U5']
  if (staged) args.push('--staged')
  else if (base) args.push(`${base}...HEAD`)
  else args.push('HEAD')
  args.push('--', '.')
  try {
    return git(args, root)
  } catch (err) {
    const msg = String(err.stderr || err.message).trim().split('\n')[0]
    throw new Error(base ? `git diff against "${base}" failed: ${msg}` : `git diff failed: ${msg}`)
  }
}

/** Files added since HEAD that git diff HEAD doesn't show yet (untracked), as a diff. */
/** @param {string} root @param {string[] | null} include @param {string[]} ignore */
export function untrackedAsDiff(root, include, ignore) {
  let list = []
  try {
    list = git(['ls-files', '--others', '--exclude-standard'], root).split('\n').filter(Boolean)
  } catch {
    return ''
  }
  const exts = new Set((include && include.length ? include : DEFAULT_EXTENSIONS))
  const ignoreRes = ignore.map(globToRegExp)
  let out = ''
  for (const rel of list) {
    if (!exts.has(path.extname(rel).toLowerCase()) || ignoreRes.some(r => r.test(rel))) continue
    const abs = path.join(root, rel)
    let st
    try {
      st = fs.lstatSync(abs)
    } catch {
      continue
    }
    if (!st.isFile() || st.size > MAX_FILE_BYTES) continue
    const lines = fs.readFileSync(abs, 'utf8').split('\n')
    out += `diff --git a/${rel} b/${rel}\nnew file mode 100644\n--- /dev/null\n+++ b/${rel}\n@@ -0,0 +1,${lines.length} @@\n`
    out += lines.map(l => `+${l}`).join('\n') + '\n'
  }
  return out
}

// ---------------------------------------------------------------------------
// Tool calls from the server (it can only ask; the CLI decides)
// ---------------------------------------------------------------------------

/** Read a file the review asked for, only if it is a regular file inside the project. */
export function safeReadFile(root, requested) {
  const rel = String(requested || '').replace(/\\/g, '/')
  if (!rel || rel.startsWith('/') || /^[A-Za-z]:/.test(rel) || rel.split('/').includes('..')) {
    return { ok: false, text: `Refused: ${rel || '(empty path)'} is outside the project.` }
  }
  const abs = path.resolve(root, rel)
  let real
  try {
    real = fs.realpathSync(abs)
  } catch {
    return { ok: false, text: `File not found: ${rel}` }
  }
  const realRoot = fs.realpathSync(root)
  if (real !== realRoot && !real.startsWith(realRoot + path.sep)) {
    return { ok: false, text: `Refused: ${rel} points outside the project.` }
  }
  const st = fs.statSync(real)
  if (!st.isFile()) return { ok: false, text: `Not a file: ${rel}` }
  if (st.size > MAX_FILE_BYTES) return { ok: false, text: `Skipped: ${rel} is larger than ${MAX_FILE_BYTES / 1000} KB.` }
  return { ok: true, text: fs.readFileSync(real, 'utf8') }
}

/** Run one tool call locally. Unknown tools get a refusal, never an exception. */
export function runToolCall(root, call) {
  const args = call.arguments || {}
  if (call.tool_name === 'read_file') return safeReadFile(root, args.filepath).text
  if (call.tool_name === 'search_code' || call.tool_name === 'find_symbol') {
    const q = String(args.query ?? args.symbol ?? '').slice(0, 200)
    if (!q) return 'Empty search.'
    const pattern = call.tool_name === 'find_symbol'
      ? `(def|class|function|func|interface|type|const|let|var)\\s+${q.replace(/[^\w$]/g, '')}\\b`
      : q
    try {
      const out = git(['grep', '-n', '-I', '-E', '--max-count=5', '-e', pattern], root)
      return out.split('\n').slice(0, 40).join('\n') || 'No matches.'
    } catch {
      return 'No matches.'
    }
  }
  return `Unsupported tool: ${call.tool_name}`
}
