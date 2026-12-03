import { describe, expect, it } from 'vitest'
import { diffLines, promptVariables } from '..'

describe('promptVariables', () => {
  it('finds names the backend fills in, once each, in order', () => {
    expect(promptVariables('You help {{ audience }}.', 'Summarize {{text}} for {{audience}}')).toEqual(['audience', 'text'])
  })
  it('ignores names the backend would leave as they are', () => {
    expect(promptVariables('{{my var}} {{a-b}} {{ok_1}}')).toEqual(['ok_1'])
  })
})

describe('diffLines', () => {
  it('marks removed and added lines and keeps the rest', () => {
    expect(diffLines('a\nb\nc', 'a\nB\nc\nd')).toEqual([
      { op: ' ', text: 'a' }, { op: '-', text: 'b' }, { op: '+', text: 'B' }, { op: ' ', text: 'c' }, { op: '+', text: 'd' },
    ])
  })
  it('reports no change for equal texts', () => {
    expect(diffLines('same\ntext', 'same\ntext').every(l => l.op === ' ')).toBe(true)
  })
})
