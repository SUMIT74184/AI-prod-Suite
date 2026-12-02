import { afterEach, describe, expect, it, vi } from 'vitest'
import { followRun } from '../api'

// The SSE reader talks to the backend through apiFetch; replace it with scripted responses.
// vi.mock is hoisted above the imports, so the shared state goes through vi.hoisted.
const { calls, state } = vi.hoisted(() => ({ calls: [] as { lastEventId: string | null }[], state: { script: [] as string[][] } }))

vi.mock('@/lib/api', () => ({
  apiFetch: vi.fn(async (_path: string, init: RequestInit) => {
    calls.push({ lastEventId: new Headers(init.headers).get('Last-Event-ID') })
    const chunks = state.script.shift() ?? []
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const c of chunks) controller.enqueue(new TextEncoder().encode(c))
        controller.close()
      },
    })
    return new Response(stream, { status: 200 })
  }),
  apiError: vi.fn(async () => 'error'),
}))

const ev = (seq: number, type: string, extra: Record<string, unknown> = {}) =>
  `id: ${seq}\nevent: ${type}\ndata: ${JSON.stringify({ seq, node_id: null, at: '2026-01-01T00:00:00Z', ...extra })}\n\n`

afterEach(() => {
  calls.length = 0
  state.script = []
})

describe('followRun', () => {
  it('parses events split across chunks and stops at the final one', async () => {
    const whole = ev(1, 'run.queued') + ': keep-alive\n\n' + ev(2, 'step.succeeded', { node_id: 'a', preview: 'ok' }) + ev(3, 'run.succeeded')
    state.script = [[whole.slice(0, 17), whole.slice(17, 90), whole.slice(90)]]
    const seen: string[] = []
    await new Promise<void>(resolve => {
      followRun('r1', e => {
        seen.push(`${e.seq}:${e.type}${e.node_id ? `:${e.node_id}` : ''}`)
        if (e.type === 'run.succeeded') setTimeout(resolve, 20)
      })
    })
    expect(seen).toEqual(['1:run.queued', '2:step.succeeded:a', '3:run.succeeded'])
    expect(calls).toHaveLength(1)
  })

  it('reconnects after a dropped stream, resuming from the last event id', async () => {
    state.script = [[ev(1, 'run.queued'), ev(2, 'run.started')], [ev(3, 'run.failed', { error: 'boom' })]]
    const seen: number[] = []
    await new Promise<void>(resolve => {
      followRun('r2', e => {
        seen.push(e.seq)
        if (e.type === 'run.failed') setTimeout(resolve, 20)
      })
    })
    expect(seen).toEqual([1, 2, 3])
    expect(calls.map(c => c.lastEventId)).toEqual(['0', '2'])
  }, 10_000)

  it('stops when the caller stops it', async () => {
    state.script = [[ev(1, 'run.queued')]]
    const onGiveUp = vi.fn()
    const stop = followRun('r3', () => stop(), { onGiveUp })
    await new Promise(r => setTimeout(r, 1500))
    expect(onGiveUp).not.toHaveBeenCalled()
    expect(calls).toHaveLength(1)
  })
})
