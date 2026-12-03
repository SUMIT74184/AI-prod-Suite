import type { Edge, Node } from 'reactflow'
import type { BlockDef, BlockKind, Definition, DefinitionNode, StepStatus } from './types'

/** What a canvas node carries. `config` is what the engine runs; the rest is display. */
export interface StepData {
  blockType: string
  name: string
  config: Record<string, unknown>
  retry?: { max_attempts: number; backoff_s: number }
  timeout_s?: number
  on_error?: 'fail' | 'continue'
  // display only, never saved
  status?: StepStatus | 'idle'
  statusNote?: string
  durationMs?: number | null
  editable?: boolean
  issues?: string[]
  step?: number
  isLeaf?: boolean
  /** A condition's exits with nothing connected yet */
  freeHandles?: ('true' | 'false')[]
  visual?: BlockVisual
  onRemove?: () => void
}

export interface BlockVisual {
  icon: string
  accent: string
  category: string
  hint: string
  isTrigger: boolean
  isCondition: boolean
  available: boolean
  unavailableReason: string | null
}

export const KIND_STYLE: Record<BlockKind, { accent: string; category: string }> = {
  trigger: { accent: '#a0c3ec', category: 'Trigger' },
  ai: { accent: '#c4b5fd', category: 'AI' },
  data: { accent: '#ffc285', category: 'Transform' },
  logic: { accent: '#ffc285', category: 'Logic' },
  action: { accent: '#ff7a17', category: 'Action' },
  output: { accent: '#ff7a17', category: 'Output' },
}

export function visualFor(block: BlockDef | undefined, config: Record<string, unknown>): BlockVisual {
  if (!block) return { icon: 'cog', accent: '#6b7280', category: 'Unknown', hint: 'This block no longer exists', isTrigger: false, isCondition: false, available: false, unavailableReason: 'This block no longer exists' }
  const preset = block.presets.find(p => p.key === config.preset)
  return {
    icon: preset?.icon ?? block.icon,
    accent: KIND_STYLE[block.kind].accent,
    category: KIND_STYLE[block.kind].category,
    hint: preset?.description ?? block.description,
    isTrigger: block.kind === 'trigger',
    isCondition: block.type === 'logic.condition',
    available: block.available,
    unavailableReason: block.unavailable_reason,
  }
}

// ─── Picker entries: every block, and every AI preset as its own entry ───

export interface PickerItem {
  key: string
  label: string
  hint: string
  icon: string
  kind: BlockKind
  blockType: string
  preset?: string
  available: boolean
  unavailableReason: string | null
}

export function pickerItems(blocks: BlockDef[]): PickerItem[] {
  return blocks.flatMap(b => {
    const base: PickerItem = { key: b.type, label: b.name, hint: b.description, icon: b.icon, kind: b.kind, blockType: b.type, available: b.available, unavailableReason: b.unavailable_reason }
    if (!b.presets.length) return [base]
    return [
      ...b.presets.map(p => ({ ...base, key: `${b.type}:${p.key}`, label: p.name, hint: p.description, icon: p.icon, preset: p.key })),
      { ...base, label: 'Custom AI step', hint: 'Write your own instructions' },
    ]
  })
}

// ─── Definition <-> canvas ───

export function fromDefinition(def: Definition): { nodes: Node<StepData>[]; edges: Edge[] } {
  return {
    nodes: def.nodes.map(n => ({
      id: n.id,
      type: 'custom',
      position: n.position ?? { x: 0, y: 0 },
      data: { blockType: n.type, name: n.name, config: n.config ?? {}, retry: n.retry, timeout_s: n.timeout_s, on_error: n.on_error },
    })),
    edges: def.edges.map(e => ({
      id: e.id || `e${e.source}${e.source_handle ? `:${e.source_handle}` : ''}-${e.target}`,
      source: e.source, target: e.target, type: 'custom', sourceHandle: e.source_handle ?? null,
    })),
  }
}

export function toDefinition(nodes: Node<StepData>[], edges: Edge[]): Definition {
  return {
    schema_version: 1,
    nodes: nodes.map(n => {
      const out: DefinitionNode = {
        id: n.id, type: n.data.blockType, name: n.data.name, config: n.data.config,
        position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
      }
      if (n.data.retry) out.retry = n.data.retry
      if (n.data.timeout_s) out.timeout_s = n.data.timeout_s
      if (n.data.on_error && n.data.on_error !== 'fail') out.on_error = n.data.on_error
      return out
    }),
    edges: edges.map(e => {
      const handle = e.sourceHandle === 'true' || e.sourceHandle === 'false' ? e.sourceHandle : undefined
      return handle ? { id: e.id, source: e.source, target: e.target, source_handle: handle } : { id: e.id, source: e.source, target: e.target }
    }),
  }
}

/** Node ids in an order where every step comes after its parents (cycles go last). */
export function topoOrder(nodeIds: string[], edges: { source: string; target: string }[]): string[] {
  const indeg = new Map(nodeIds.map(id => [id, 0]))
  for (const e of edges) if (indeg.has(e.source) && indeg.has(e.target)) indeg.set(e.target, indeg.get(e.target)! + 1)
  const queue = nodeIds.filter(id => indeg.get(id) === 0)
  const out: string[] = []
  while (queue.length) {
    const id = queue.shift()!
    out.push(id)
    for (const e of edges) {
      if (e.source !== id || !indeg.has(e.target)) continue
      indeg.set(e.target, indeg.get(e.target)! - 1)
      if (indeg.get(e.target) === 0) queue.push(e.target)
    }
  }
  return [...out, ...nodeIds.filter(id => !out.includes(id))]
}

export function ancestors(id: string, edges: { source: string; target: string }[]): Set<string> {
  const seen = new Set<string>()
  const stack = edges.filter(e => e.target === id).map(e => e.source)
  while (stack.length) {
    const n = stack.pop()!
    if (seen.has(n)) continue
    seen.add(n)
    stack.push(...edges.filter(e => e.target === n).map(e => e.source))
  }
  return seen
}

/** A readable, unique step id: "extract_skills", "extract_skills_2"… (used in {{steps.<id>…}}). */
export function newStepId(label: string, taken: string[]): string {
  const base = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 40) || 'step'
  if (!taken.includes(base)) return base
  for (let i = 2; ; i++) if (!taken.includes(`${base}_${i}`)) return `${base}_${i}`
}

/** Starting config for a new step, wired to read from the step it follows. */
export function initialConfig(block: BlockDef, preset: string | undefined, parent?: { id: string; isTrigger: boolean; textOutput: boolean }): Record<string, unknown> {
  const config: Record<string, unknown> = { ...block.default_config }
  if (block.type === 'ai.prompt') config.preset = preset ?? null
  if (parent && !parent.isTrigger) {
    const ref = parent.textOutput ? `{{steps.${parent.id}.output.text}}` : `{{steps.${parent.id}.output}}`
    if (block.type === 'ai.prompt') config.input = ref
    if (block.type === 'output.display') config.value = ref
  }
  return config
}

export function producesText(block: BlockDef | undefined, config: Record<string, unknown>): boolean {
  if (block?.type === 'ai.library_prompt') return (config.output_format ?? 'text') === 'text'
  if (!block || block.type !== 'ai.prompt') return false
  const preset = block.presets.find(p => p.key === config.preset)
  return (config.output_format ?? preset?.output_format ?? 'text') === 'text'
}

/** The example from the plan: upload a resume, analyse it two ways at once, rewrite it, show it. */
export const RESUME_EXAMPLE: Definition = {
  schema_version: 1,
  nodes: [
    { id: 'resume', type: 'trigger.file_upload', name: 'Upload resume', config: { accept: ['pdf', 'docx', 'txt'], max_chars: 100000 }, position: { x: 0, y: 0 } },
    { id: 'skills', type: 'ai.prompt', name: 'Extract skills', config: { preset: 'extract_skills', instructions: '', input: '{{trigger.text}}', output_format: null, max_input_chars: 60000 }, position: { x: -150, y: 184 } },
    { id: 'experience', type: 'ai.prompt', name: 'Analyze experience', config: { preset: 'analyze_experience', instructions: '', input: '{{trigger.text}}', output_format: null, max_input_chars: 60000 }, position: { x: 150, y: 184 } },
    {
      id: 'improve', type: 'ai.prompt', name: 'Improve resume',
      config: {
        preset: 'improve_resume',
        instructions: 'Skills found: {{steps.skills.output.skills}}. Gaps to address: {{steps.experience.output.gaps}}.',
        input: '{{trigger.text}}', output_format: null, max_input_chars: 60000,
      },
      position: { x: 0, y: 368 },
    },
    { id: 'show', type: 'output.display', name: 'Show result', config: { label: 'Improved resume', value: '{{steps.improve.output.text}}', format: 'markdown' }, position: { x: 0, y: 552 } },
  ],
  edges: [
    { source: 'resume', target: 'skills' }, { source: 'resume', target: 'experience' },
    { source: 'skills', target: 'improve' }, { source: 'experience', target: 'improve' },
    { source: 'improve', target: 'show' },
  ],
}
