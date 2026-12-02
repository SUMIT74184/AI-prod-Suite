// Applying suggested fixes to files: show each change, ask, then edit the file.

import * as fs from 'node:fs'
import * as path from 'node:path'
import chalk from 'chalk'

/**
 * Replace `original` with `suggested` in `content`.
 * Exact match first; otherwise match the same lines ignoring indentation and
 * trailing spaces, and re-indent the replacement to fit.
 * Returns { content, how } or null when the original code isn't there (any more).
 */
export function applyPatch(content, original, suggested) {
  const idx = content.indexOf(original)
  if (original && idx !== -1) {
    return { content: content.slice(0, idx) + suggested + content.slice(idx + original.length), how: 'exact' }
  }
  const lines = content.split('\n')
  const want = original.split('\n').map(l => l.trim()).filter(Boolean)
  if (!want.length) return null
  for (let i = 0; i < lines.length; i++) {
    let j = i, k = 0
    const start = i
    while (j < lines.length && k < want.length) {
      if (!lines[j].trim()) { j++; continue }
      if (lines[j].trim() !== want[k]) break
      j++; k++
    }
    if (k === want.length) {
      const indent = /^\s*/.exec(lines[start])[0]
      const sugLines = suggested.split('\n')
      const baseIndent = Math.min(...sugLines.filter(l => l.trim()).map(l => /^\s*/.exec(l)[0].length))
      const reindented = sugLines.map(l => (l.trim() ? indent + l.slice(Number.isFinite(baseIndent) ? baseIndent : 0) : l))
      return { content: [...lines.slice(0, start), ...reindented, ...lines.slice(j)].join('\n'), how: 'whitespace' }
    }
  }
  return null
}

export function showPatch(fx, finding) {
  const out = []
  out.push('')
  out.push(`${chalk.bold(fx.file_path)} ${chalk.gray('—')} ${finding ? `${chalk.red(finding.severity)} ${finding.description}` : ''}`)
  for (const l of fx.original_code.split('\n')) out.push(chalk.red(`  - ${l}`))
  for (const l of fx.suggested_code.split('\n')) out.push(chalk.green(`  + ${l}`))
  return out.join('\n')
}

/**
 * Go through the fixes. `ask(question)` returns y / n / a (all) / q (quit).
 * Returns { applied, skipped, failed: [{ file, reason }] }.
 */
export async function applyFixes(fixes, { root, findings, ask, yes = false, dryRun = false, log = console.log }) {
  const summary = { applied: 0, skipped: 0, failed: [] }
  let all = yes
  for (const fx of fixes) {
    if (!fx.file_path) {
      summary.failed.push({ file: '(unknown file)', reason: 'the fix does not name a file' })
      continue
    }
    const abs = path.resolve(root, fx.file_path)
    const rel = path.relative(root, abs)
    if (rel.startsWith('..') || path.isAbsolute(rel) || !fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
      summary.failed.push({ file: fx.file_path, reason: 'file not found in this project' })
      continue
    }
    const finding = findings.find(f => f.id === fx.finding_id)
    log(showPatch(fx, finding))
    if (dryRun) { summary.skipped++; continue }
    let answer = all ? 'y' : await ask(`Apply this fix? ${chalk.gray('[y]es / [n]o / [a]ll / [q]uit')} `)
    if (answer === 'q') break
    if (answer === 'a') { all = true; answer = 'y' }
    if (answer !== 'y') { summary.skipped++; continue }
    const content = fs.readFileSync(abs, 'utf8')
    const patched = applyPatch(content, fx.original_code, fx.suggested_code)
    if (!patched) {
      summary.failed.push({ file: fx.file_path, reason: 'the original code is no longer in the file' })
      log(chalk.yellow('  ! Could not find the original code; the file may have changed since the review.'))
      continue
    }
    fs.writeFileSync(abs, patched.content)
    summary.applied++
    log(chalk.green(`  ✓ Applied${patched.how === 'whitespace' ? ' (matched ignoring indentation)' : ''}`))
  }
  return summary
}
