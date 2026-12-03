// Helpers shared by the Prompt Library and the workflow "Library prompt" step.

// Same rule as the backend (backend/app/prompt_playground/utils/variable_parser.py): only these names are filled in
const VARIABLE = /\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g

/** The {{variable}} names in the texts, in order of first appearance. */
export function promptVariables(...texts: string[]): string[] {
  const names: string[] = []
  for (const t of texts) for (const m of t.matchAll(VARIABLE)) if (!names.includes(m[1])) names.push(m[1])
  return names
}

export type DiffLine = { op: ' ' | '-' | '+'; text: string }

/** Line diff by longest common subsequence: enough for prompts, which are short. */
export function diffLines(a: string, b: string): DiffLine[] {
  const x = a.split('\n'), y = b.split('\n')
  const n = x.length, m = y.length
  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0))
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
    lcs[i][j] = x[i] === y[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1])
  }
  const out: DiffLine[] = []
  let i = 0, j = 0
  while (i < n && j < m) {
    if (x[i] === y[j]) { out.push({ op: ' ', text: x[i] }); i++; j++ }
    else if (lcs[i + 1][j] >= lcs[i][j + 1]) out.push({ op: '-', text: x[i++] })
    else out.push({ op: '+', text: y[j++] })
  }
  while (i < n) out.push({ op: '-', text: x[i++] })
  while (j < m) out.push({ op: '+', text: y[j++] })
  return out
}
