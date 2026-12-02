// Running a review: on the Lumina server (default) or offline with your own key.

import { createHash } from 'node:crypto'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { configDir } from './config.mjs'
import { client } from './api.mjs'
import { runToolCall } from './files.mjs'
import { pickLocal, reviewLocally } from './local.mjs'

const MAX_TOOL_ROUNDS = 5

/**
 * Decide where the review runs.
 *   --local          → offline with your own key
 *   logged in        → the server
 *   not logged in    → offline if a key is available (with a note), else an error
 */
export function chooseEngine(config, opts) {
  if (opts.local) {
    const local = pickLocal(config, { model: opts.model })
    return local.error ? { error: local.error } : { kind: 'local', ...local }
  }
  if (config.token) return { kind: 'server' }
  const local = pickLocal(config, { model: opts.model })
  if (local.error) {
    return { error: 'You are not logged in. Run `lumina login` to review with your Lumina workspace, '
      + 'or set GEMINI_API_KEY and use --local.' }
  }
  return { kind: 'local', ...local, note: 'Not logged in: reviewed offline with your own key. Run `lumina login` for workspace reviews.' }
}

/** Run a review and return { result, engineLabel, conversationId }. */
export async function runReview({ config, engine, input, source, repo, rules, root, save, title, onProgress = () => {} }) {
  if (engine.kind === 'local') {
    onProgress(`Reviewing offline with ${engine.provider} · ${engine.model}…`)
    const result = await reviewLocally(input, rules, engine)
    return { result, engineLabel: `offline · ${engine.model}`, conversationId: null }
  }

  const api = client(config)
  onProgress('Reviewing on the Lumina server…')
  let res = await api.startReview({ repo_name: repo, git_diff: input, source, rules, save, title })
  for (let round = 0; res.status === 'pending_tools'; round++) {
    if (round >= MAX_TOOL_ROUNDS) throw new Error('The review kept asking for more files; stopping.')
    const calls = res.tool_calls || []
    onProgress(`Sending ${calls.length} file${calls.length === 1 ? '' : 's'} the reviewer asked for…`)
    const results = calls.map(call => ({ tool_call_id: call.id, result: runToolCall(root, call) }))
    res = await api.sendToolResults(res.session_id, results)
  }
  const { status, session_id, conversation_id, ...result } = res
  return { result, engineLabel: 'Lumina server', conversationId: conversation_id }
}

// ---------------------------------------------------------------------------
// The last review, so `lumina fix` can reuse it while the files are unchanged
// ---------------------------------------------------------------------------

const sha = text => createHash('sha256').update(text).digest('hex')

function cachePath(root) {
  return path.join(configDir(), 'last-review', `${sha(path.resolve(root)).slice(0, 16)}.json`)
}

export function saveLastReview(root, files, result) {
  try {
    const file = cachePath(root)
    fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 })
    const hashes = Object.fromEntries(files.map(f => [f.rel, sha(f.content)]))
    fs.writeFileSync(file, JSON.stringify({ at: Date.now(), hashes, result }), { mode: 0o600 })
  } catch {
    // caching is best effort
  }
}

/** The cached review if every file it covered is unchanged, else null. */
export function loadLastReview(root, rels) {
  try {
    const cached = JSON.parse(fs.readFileSync(cachePath(root), 'utf8'))
    if (Date.now() - cached.at > 24 * 3600 * 1000) return null
    for (const rel of rels) {
      const abs = path.join(root, rel)
      if (!cached.hashes[rel] || !fs.existsSync(abs) || sha(fs.readFileSync(abs, 'utf8')) !== cached.hashes[rel]) return null
    }
    return cached.result
  } catch {
    return null
  }
}
