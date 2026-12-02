import { describe, expect, it } from 'vitest'
import type { Node } from 'reactflow'
import {
  ancestors, fromDefinition, initialConfig, newStepId, pickerItems, producesText, RESUME_EXAMPLE, toDefinition,
  topoOrder, visualFor, type StepData,
} from '../graph'
import type { BlockDef, Definition } from '../types'

const block = (over: Partial<BlockDef>): BlockDef => ({
  type: 'x.y', kind: 'action', name: 'X', description: 'does x', icon: 'cog', available: true, unavailable_reason: null,
  side_effects: false, default_attempts: 1, default_timeout_s: 60, config_schema: {}, default_config: {},
  output_schema: {}, presets: [], ...over,
})

const AI = block({
  type: 'ai.prompt', kind: 'ai', name: 'AI step', default_config: { preset: 'summarize', input: '{{trigger.text}}' },
  presets: [
    { key: 'summarize', name: 'Summarize', description: 'Condense', icon: 'brain', output_format: 'text' },
    { key: 'extract_skills', name: 'Extract skills', description: 'Skills', icon: 'sparkles', output_format: 'json', shape: { skills: [] } },
  ],
})
const DISPLAY = block({ type: 'output.display', kind: 'output', default_config: { value: '{{trigger.text}}' } })

describe('definition <-> canvas', () => {
  it('round-trips the resume example, including positions', () => {
    const { nodes, edges } = fromDefinition(RESUME_EXAMPLE)
    expect(toDefinition(nodes, edges)).toEqual({
      ...RESUME_EXAMPLE,
      edges: RESUME_EXAMPLE.edges.map(e => ({ id: `e${e.source}-${e.target}`, ...e })),
    })
  })

  it('keeps a condition exit as source_handle and drops display-only data', () => {
    const def: Definition = {
      schema_version: 1,
      nodes: [
        { id: 't', type: 'trigger.manual', name: 'Start', config: {}, position: { x: 0, y: 0 } },
        { id: 'c', type: 'logic.condition', name: 'Check', config: { value: 1, operator: 'is_true' }, position: { x: 0, y: 100 } },
        { id: 'a', type: 'x.y', name: 'A', config: {}, position: { x: -100, y: 200 }, on_error: 'continue', timeout_s: 9 },
      ],
      edges: [{ source: 't', target: 'c' }, { source: 'c', target: 'a', source_handle: 'false' }],
    }
    const { nodes, edges } = fromDefinition(def)
    expect(edges[1]).toMatchObject({ id: 'ec:false-a', sourceHandle: 'false' })
    const shown = nodes.map(n => ({ ...n, data: { ...n.data, status: 'running', issues: ['x'], step: 2 } })) as Node<StepData>[]
    const back = toDefinition(shown, edges)
    expect(back.edges[1]).toEqual({ id: 'ec:false-a', source: 'c', target: 'a', source_handle: 'false' })
    expect(back.edges[0]).not.toHaveProperty('source_handle')
    expect(back.nodes[2]).toEqual(def.nodes[2])
    expect(JSON.stringify(back)).not.toContain('running')
  })
})

describe('graph helpers', () => {
  const edges = [{ source: 't', target: 'a' }, { source: 't', target: 'b' }, { source: 'a', target: 'j' }, { source: 'b', target: 'j' }]

  it('orders parents before children', () => {
    const order = topoOrder(['j', 'b', 'a', 't'], edges)
    expect(order[0]).toBe('t')
    expect(order.indexOf('j')).toBe(3)
  })

  it('puts steps in a loop last instead of dropping them', () => {
    expect(topoOrder(['t', 'x', 'y'], [{ source: 't', target: 'x' }, { source: 'x', target: 'y' }, { source: 'y', target: 'x' }]))
      .toEqual(['t', 'x', 'y'])
  })

  it('finds every step upstream of a join', () => {
    expect([...ancestors('j', edges)].sort()).toEqual(['a', 'b', 't'])
    expect(ancestors('t', edges).size).toBe(0)
  })

  it('makes readable unique step ids', () => {
    expect(newStepId('Extract Skills', [])).toBe('extract_skills')
    expect(newStepId('Extract Skills', ['extract_skills', 'extract_skills_2'])).toBe('extract_skills_3')
    expect(newStepId('!!!', [])).toBe('step')
  })
})

describe('new steps', () => {
  it('reads the text of the step it follows', () => {
    expect(initialConfig(AI, 'summarize', { id: 'sum', isTrigger: false, textOutput: true }).input).toBe('{{steps.sum.output.text}}')
    expect(initialConfig(DISPLAY, undefined, { id: 'x', isTrigger: false, textOutput: false }).value).toBe('{{steps.x.output}}')
    expect(initialConfig(AI, 'summarize', { id: 't', isTrigger: true, textOutput: false }).input).toBe('{{trigger.text}}')
    expect(initialConfig(AI, undefined).preset).toBeNull()
  })

  it('knows which AI tasks produce text', () => {
    expect(producesText(AI, { preset: 'summarize' })).toBe(true)
    expect(producesText(AI, { preset: 'extract_skills' })).toBe(false)
    expect(producesText(AI, { preset: 'extract_skills', output_format: 'text' })).toBe(true)
    expect(producesText(DISPLAY, {})).toBe(false)
  })

  it('lists each AI preset as its own picker entry, and unavailable blocks with their reason', () => {
    const mail = block({ type: 'action.send_email', available: false, unavailable_reason: 'Email isn’t set up' })
    const items = pickerItems([AI, mail])
    expect(items.map(i => i.key)).toEqual(['ai.prompt:summarize', 'ai.prompt:extract_skills', 'ai.prompt', 'action.send_email'])
    expect(items[3]).toMatchObject({ available: false, unavailableReason: 'Email isn’t set up' })
    expect(visualFor(AI, { preset: 'extract_skills' })).toMatchObject({ icon: 'sparkles', hint: 'Skills', isTrigger: false })
    expect(visualFor(undefined, {})).toMatchObject({ available: false, category: 'Unknown' })
  })
})
