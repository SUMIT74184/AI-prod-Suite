import { Handle, Position, NodeProps } from 'reactflow'
import { Trash2, Check, Plus, Loader2, Zap, AlertTriangle, Minus, RotateCw, GripVertical } from 'lucide-react'
import type { StepData } from '@/lib/workflows/graph'
import BlockIcon from './block-icon'

export type WorkflowNodeData = StepData
export const CARD_W = 264

export function bubbleFill(accent: string) {
  return `color-mix(in srgb, ${accent} 16%, var(--ws-surface-181a1f))`
}

// Keep the canvas useful at a glance without opening every inspector.
function configPreview(data: StepData): { label: string; value: string } {
  const c = data.config
  const value = (key: string, fallback: string) => typeof c[key] === 'string' && c[key] ? String(c[key]) : fallback
  switch (data.blockType) {
    case 'action.http_request': {
      const url = value('url', '')
      let endpoint = 'Set request URL'
      if (url && url !== 'https://') {
        try { const parsed = new URL(url); endpoint = parsed.host + parsed.pathname }
        catch { endpoint = url.split('?')[0] }
      }
      return { label: value('method', 'POST'), value: endpoint }
    }
    case 'trigger.file_upload':
      return { label: 'FILES', value: Array.isArray(c.accept) && c.accept.length ? c.accept.map(String).join(' · ').toUpperCase() : 'Choose accepted files' }
    case 'trigger.manual': return { label: 'START', value: 'Run manually' }
    case 'trigger.webhook': return { label: 'EVENT', value: 'Incoming webhook' }
    case 'trigger.schedule': return { label: 'CRON', value: value('cron', 'Set a schedule') }
    case 'action.send_email': return { label: 'TO', value: value('to', 'Add a recipient') }
    case 'output.display': return { label: value('format', 'text').toUpperCase(), value: value('label', 'Workflow result') }
    case 'output.export_pdf': return { label: 'PDF', value: value('filename', 'report') }
    case 'ai.prompt': return { label: 'PROMPT', value: value('instructions', data.visual?.hint || 'Add instructions') }
    case 'ai.library_prompt': return { label: c.version ? `LIBRARY · V${c.version}` : 'LIBRARY · LIVE', value: value('prompt_name', 'Choose a prompt') }
    case 'logic.condition': return { label: 'IF', value: value('operator', 'is not empty').replace(/_/g, ' ') }
    case 'data.store_read':
    case 'data.store_write': return { label: 'TABLE', value: value('table', 'Choose a table') }
    default: return { label: 'STEP', value: data.visual?.hint || 'Configure this step' }
  }
}

const BLOCK_ACCENTS: Record<string, string> = {
  'action.http_request': '#7eb6f6',
  'trigger.file_upload': '#a99af4',
  'action.send_email': '#e5b579',
  'output.display': '#79c9b0',
  'output.export_pdf': '#ee9b9b',
}

export default function WorkflowNode({ id, data, selected }: NodeProps<StepData>) {
  const visual = data.visual ?? { icon: 'cog', accent: '#9ca3af', category: 'Step', hint: '', isTrigger: false, isCondition: false, available: true, unavailableReason: null }
  const status = data.status || 'idle'
  const issues = data.issues ?? []
  const accent = BLOCK_ACCENTS[data.blockType] ?? visual.accent
  const preview = configPreview(data)
  const isRunning = status === 'running'
  const isDone = status === 'succeeded'
  const isError = status === 'failed'
  const isOff = status === 'skipped' || status === 'cancelled'
  const needsAttention = issues.length > 0 || !visual.available
  const statusText = isRunning ? (data.statusNote?.startsWith('Retrying') ? 'Retrying' : 'Running')
    : isDone ? 'Completed' : isError ? 'Failed' : isOff ? (status === 'cancelled' ? 'Cancelled' : 'Skipped')
      : status === 'pending' ? 'Pending' : needsAttention ? 'Needs setup' : 'Not run yet'
  const statusDetail = data.statusNote || issues[0] || (!visual.available ? visual.unavailableReason : '') || statusText
  const handleStyle: React.CSSProperties = {
    width: 9, height: 9, background: 'var(--ws-surface-181a1f)', border: '2px solid #636975', borderRadius: 3,
  }

  return (
    <div className="group relative" style={{ width: CARD_W, opacity: isOff ? 0.6 : 1 }}>
      <div
        className="relative overflow-hidden rounded-xl border border-[var(--ws-line)]/20 bg-[var(--ws-surface-181a1f)] transition-[border-color,box-shadow] duration-200 group-hover:border-[var(--ws-line)]/25"
        style={{
          borderColor: selected ? accent : isError || needsAttention ? '#a65e55' : isRunning ? accent : isDone ? '#427563' : undefined,
          boxShadow: selected ? `0 0 0 3px color-mix(in srgb, ${accent} 14%, transparent), 0 8px 24px #0005` : '0 3px 8px #0003, 0 1px 2px #0004',
        }}
      >
        <div className="flex h-[52px] items-center gap-2.5 px-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border [&>svg]:h-4 [&>svg]:w-4" style={{ background: bubbleFill(accent), color: accent, borderColor: `color-mix(in srgb, ${accent} 22%, transparent)` }}>
            <BlockIcon name={visual.icon} />
          </span>
          <div className="min-w-0 flex-1">
            <p className="mb-0.5 flex items-center gap-1 text-[9px] font-medium uppercase tracking-[0.1em] text-gray-400">
              {visual.isTrigger && <Zap className="h-2.5 w-2.5" style={{ color: accent }} />}
              {visual.category}<span className="text-gray-600">/</span><span className="tabular-nums">{String(data.step ?? 1).padStart(2, '0')}</span>
            </p>
            <p className="truncate text-[13px] font-medium leading-tight text-[var(--ws-ink)]" title={data.name}>{data.name || 'Untitled step'}</p>
          </div>
          <GripVertical className="h-3.5 w-3.5 shrink-0 text-gray-600 opacity-0 transition-opacity group-hover:opacity-100" />
        </div>

        <div className="mx-3 mb-2 flex h-6 min-w-0 items-center gap-2 rounded-md border border-[var(--ws-line)]/[0.04] bg-[var(--ws-surface-101216)] px-2">
          <span className="shrink-0 font-mono text-[9px] font-medium tracking-wide" style={{ color: accent }}>{preview.label}</span>
          <span className="h-2.5 w-px shrink-0 bg-[var(--ws-overlay)]/10" />
          <span className="truncate font-mono text-[10px] text-gray-300" title={preview.value}>{preview.value}</span>
        </div>

        <div className="flex h-[26px] items-center justify-between border-t border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.015] px-3">
          <span title={statusDetail} role="status" className={`flex min-w-0 items-center gap-1.5 text-[9px] ${isError || needsAttention ? 'text-red-300' : isDone ? 'text-emerald-300' : isRunning ? 'text-amber-300' : 'text-gray-400'}`}>
            {isRunning ? (data.statusNote?.startsWith('Retrying') ? <RotateCw className="h-2.5 w-2.5 animate-spin" /> : <Loader2 className="h-2.5 w-2.5 animate-spin" />)
              : isDone ? <Check className="h-2.5 w-2.5" /> : isError || needsAttention ? <AlertTriangle className="h-2.5 w-2.5" />
                : isOff ? <Minus className="h-2.5 w-2.5" /> : <span className="h-1 w-1 rounded-full bg-current opacity-60" />}
            <span className="truncate">{statusText}</span>
            {data.durationMs != null && <span className="ml-1 font-mono text-gray-400">{data.durationMs < 1000 ? `${Math.round(data.durationMs)}ms` : `${(data.durationMs / 1000).toFixed(1)}s`}</span>}
          </span>
          {visual.isCondition ? <span className="flex gap-2 text-[8px]"><span className="text-emerald-300/70">Yes</span><span className="text-red-300/70">No</span></span> : <span className="text-[9px] text-gray-500">{visual.isTrigger ? 'Trigger' : 'Step'}</span>}
        </div>
      </div>

      {!isRunning && data.editable !== false && (
        <button type="button" onClick={e => {
          e.stopPropagation()
          if (data.onRemove) data.onRemove()
          else window.dispatchEvent(new CustomEvent('workflow-node-remove', { detail: { id } }))
        }} className="nodrag nopan absolute -right-8 top-3 flex h-6 w-6 items-center justify-center rounded-md border border-[var(--ws-line)]/10 bg-[var(--ws-surface-181a1f)] text-gray-400 opacity-0 transition-opacity hover:text-red-300 focus-visible:opacity-100 group-hover:opacity-100" title="Delete this step" aria-label="Remove node">
          <Trash2 className="h-3 w-3" />
        </button>
      )}

      {!visual.isTrigger && <Handle type="target" position={Position.Top} style={{ ...handleStyle, top: -4 }} />}
      {visual.isCondition ? (['true', 'false'] as const).map(h => (
        <Handle key={h} id={h} type="source" position={Position.Bottom} style={{ ...handleStyle, bottom: -4, left: h === 'true' ? '30%' : '70%', borderColor: h === 'true' ? '#79c9b0' : '#d68b8b' }} />
      )) : <Handle type="source" position={Position.Bottom} style={{ ...handleStyle, bottom: -4 }} />}

      {visual.isCondition && (data.freeHandles?.length ?? 0) > 0 && (
        <div className="absolute left-0 right-0 top-full flex justify-between px-[calc(30%-12px)]">
          {(['true', 'false'] as const).map(h => (
            <div key={h} className="flex flex-col items-center" style={{ visibility: data.freeHandles!.includes(h) ? 'visible' : 'hidden' }}>
              <span className="h-5 w-px bg-[var(--ws-overlay)]/20" />
              <button type="button" onClick={e => {
                e.stopPropagation()
                window.dispatchEvent(new CustomEvent('workflow-node-add-next', { detail: { id, handle: h } }))
              }} className={`nodrag nopan flex h-6 items-center gap-1 rounded-md border border-[var(--ws-line)]/15 bg-[var(--ws-surface-181a1f)] px-1.5 text-[10px] hover:border-[var(--ws-line)]/40 ${h === 'true' ? 'text-emerald-300' : 'text-red-300'}`} aria-label={h === 'true' ? 'Add a step for Yes' : 'Add a step for No'}>
                <Plus className="h-3 w-3" />{h === 'true' ? 'Yes' : 'No'}
              </button>
            </div>
          ))}
        </div>
      )}
      {data.isLeaf && !visual.isCondition && (
        <div className="absolute left-1/2 top-full flex -translate-x-1/2 flex-col items-center">
          <span className="h-5 w-px bg-[var(--ws-overlay)]/20" />
          <button type="button" onClick={e => {
            e.stopPropagation()
            window.dispatchEvent(new CustomEvent('workflow-node-add-next', { detail: { id } }))
          }} className="nodrag nopan flex h-6 w-6 items-center justify-center rounded-md border border-[var(--ws-line)]/25 bg-[var(--ws-surface-181a1f)] text-gray-400 transition-colors hover:border-[#a99af4] hover:text-[var(--ws-ink)]" title="Add a step" aria-label="Add next step">
            <Plus className="h-3 w-3" />
          </button>
        </div>
      )}
    </div>
  )
}
