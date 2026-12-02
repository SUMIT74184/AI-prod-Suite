// Turning a review into terminal text, Markdown, JSON or SARIF, and deciding
// whether it should fail a hook or CI job (--fail-on).

import chalk from 'chalk'
import { SEVERITIES } from './config.mjs'

const RANK = Object.fromEntries(SEVERITIES.map((s, i) => [s, SEVERITIES.length - i]))   // critical=4 … low=1
const SEV_STYLE = {
  critical: chalk.bgRed.white.bold, high: chalk.red.bold, medium: chalk.yellow, low: chalk.gray,
}

export function filterFindings(result, only = []) {
  if (!only.length) return result
  const findings = result.findings.filter(f => only.includes(String(f.agent).toLowerCase()))
  const ids = new Set(findings.map(f => f.id))
  return { ...result, findings, fixes: result.fixes.filter(x => ids.has(x.finding_id)) }
}

export function sortFindings(findings) {
  return [...findings].sort((a, b) => (RANK[b.severity] || 0) - (RANK[a.severity] || 0)
    || String(a.line_ref).localeCompare(String(b.line_ref), undefined, { numeric: true }))
}

/** True when some finding is at least as severe as `failOn` ("none" never fails). */
export function shouldFail(result, failOn) {
  if (!failOn || failOn === 'none') return false
  return result.findings.some(f => (RANK[f.severity] || 0) >= RANK[failOn])
}

export function counts(findings) {
  const c = Object.fromEntries(SEVERITIES.map(s => [s, 0]))
  for (const f of findings) if (c[f.severity] !== undefined) c[f.severity]++
  return c
}

function scoreBar(score) {
  const filled = Math.round(score / 5)
  const color = score >= 80 ? chalk.green : score >= 50 ? chalk.yellow : chalk.red
  return color('█'.repeat(filled)) + chalk.gray('░'.repeat(20 - filled))
}

export function renderText(result, meta) {
  const out = []
  const findings = sortFindings(result.findings)
  const fixable = new Set(result.fixes.map(f => f.finding_id))
  const c = counts(findings)
  out.push('')
  out.push(`${chalk.bold('Lumina review')} ${chalk.gray('·')} ${meta.subject} ${chalk.gray(`· ${meta.engine}`)}`)
  out.push(`Health ${chalk.bold(`${result.health_score}/100`)} ${scoreBar(result.health_score)}  `
    + SEVERITIES.filter(s => c[s]).map(s => SEV_STYLE[s](`${c[s]} ${s}`)).join(chalk.gray(' · ')))
  out.push('')
  if (!findings.length) out.push(chalk.green('  ✓ No issues found.'))
  for (const f of findings) {
    const sev = SEV_STYLE[f.severity] ? SEV_STYLE[f.severity](f.severity.toUpperCase().padEnd(8)) : f.severity.padEnd(8)
    out.push(`  ${sev} ${chalk.cyan(String(f.agent).padEnd(12))} ${chalk.white(f.line_ref)}`)
    out.push(`           ${f.description}`)
    if (fixable.has(f.id)) out.push(chalk.green(`           ↳ fix available: lumina fix ${f.line_ref.split(':')[0] || ''}`.trimEnd()))
  }
  if (result.explanation) {
    out.push('')
    out.push(chalk.bold('Summary'))
    out.push(`  ${result.explanation}`)
  }
  if (result.refactoring?.length) {
    out.push('')
    out.push(chalk.bold('Refactoring tips'))
    for (const t of result.refactoring) out.push(`  • ${t}`)
  }
  if (meta.notes?.length) {
    out.push('')
    for (const n of meta.notes) out.push(chalk.gray(`  ${n}`))
  }
  out.push('')
  return out.join('\n')
}

export function renderMarkdown(result, meta) {
  const findings = sortFindings(result.findings)
  const c = counts(findings)
  const lines = [`# Lumina review: ${meta.subject}`, '',
    `**Health score:** ${result.health_score}/100 · ${SEVERITIES.map(s => `${c[s]} ${s}`).join(' · ')} · ${meta.engine}`, '']
  if (result.explanation) lines.push('## Summary', '', result.explanation, '')
  lines.push('## Findings', '')
  if (!findings.length) lines.push('No issues found.', '')
  else {
    lines.push('| Severity | Lens | Location | Issue |', '|---|---|---|---|')
    for (const f of findings) lines.push(`| ${f.severity} | ${f.agent} | \`${f.line_ref}\` | ${String(f.description).replace(/\|/g, '\\|').replace(/\n/g, ' ')} |`)
    lines.push('')
  }
  if (result.fixes.length) {
    lines.push('## Suggested fixes', '')
    for (const fx of result.fixes) {
      const f = result.findings.find(x => x.id === fx.finding_id)
      lines.push(`### ${fx.file_path || 'snippet'} — ${f ? f.description : ''}`, '', '```diff',
        ...fx.original_code.split('\n').map(l => `- ${l}`), ...fx.suggested_code.split('\n').map(l => `+ ${l}`), '```', '')
    }
  }
  if (result.refactoring?.length) lines.push('## Refactoring tips', '', ...result.refactoring.map(t => `- ${t}`), '')
  if (result.generated_tests) lines.push('## Suggested tests', '', '```', result.generated_tests.trim(), '```', '')
  return lines.join('\n')
}

export function renderJson(result, meta) {
  return JSON.stringify({ subject: meta.subject, engine: meta.engine, conversation_id: meta.conversationId || null,
    ...result }, null, 2)
}

const SARIF_LEVEL = { critical: 'error', high: 'error', medium: 'warning', low: 'note' }

/** SARIF 2.1.0, for GitHub code scanning and other tools. */
export function renderSarif(result, meta) {
  const rules = [...new Set(result.findings.map(f => `${f.agent}/${f.category}`))]
  return JSON.stringify({
    $schema: 'https://json.schemastore.org/sarif-2.1.0.json',
    version: '2.1.0',
    runs: [{
      tool: { driver: { name: 'Lumina', informationUri: 'https://example.invalid/lumina', version: '3.0.0',
        rules: rules.map(id => ({ id, shortDescription: { text: id.replace('/', ': ') } })) } },
      results: result.findings.map(f => {
        const m = /^(.*?):L?(\d+)/.exec(f.line_ref || '')
        const location = m ? [{ physicalLocation: { artifactLocation: { uri: m[1] },
          region: { startLine: Number(m[2]) } } }] : []
        return { ruleId: `${f.agent}/${f.category}`, level: SARIF_LEVEL[f.severity] || 'warning',
          message: { text: f.description }, locations: location,
          properties: { severity: f.severity, confidence: f.confidence } }
      }),
      properties: { subject: meta.subject, healthScore: result.health_score },
    }],
  }, null, 2)
}

export const FORMATS = { text: renderText, markdown: renderMarkdown, json: renderJson, sarif: renderSarif }

export function formatFromFilename(file) {
  if (/\.sarif(\.json)?$/i.test(file)) return 'sarif'
  if (/\.json$/i.test(file)) return 'json'
  if (/\.(md|markdown)$/i.test(file)) return 'markdown'
  return null
}
