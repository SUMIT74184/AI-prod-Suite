import { Handle, Position, NodeProps } from 'reactflow'
import { Trash2, Check, Plus, Loader2, Zap, AlertTriangle, Minus, RotateCw } from 'lucide-react'
import type { StepData } from '@/lib/workflows/graph'
import BlockIcon from './block-icon'

export type WorkflowNodeData = StepData

export const CARD_W = 264

// Solid, app-style fill derived from the category colour
export function bubbleFill(accent: string) {
  return `linear-gradient(150deg, color-mix(in srgb, ${accent} 72%, white) 0%, ${accent} 48%, color-mix(in srgb, ${accent} 62%, black) 100%)`
}

// Zapier-style step card: app icon, "N. Kind", name, short description
export default function WorkflowNode({ id, data, selected }: NodeProps<StepData>) {
  const visual = data.visual ?? { icon: 'cog', accent: '#6b7280', category: 'Step', hint: '', isTrigger: false, isCondition: false, available: true, unavailableReason: null }
  const status = data.status || 'idle'
  const issues = data.issues ?? []

  const handleRemove = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (data.onRemove) data.onRemove()
    else window.dispatchEvent(new CustomEvent('workflow-node-remove', { detail: { id } }))
  }

  const isRunning = status === 'running'
  const isDone = status === 'succeeded'
  const isError = status === 'failed'
  const isOff = status === 'skipped' || status === 'cancelled'

  const handleStyle: React.CSSProperties = {
    width: 8,
    height: 8,
    background: '#0a0a0b',
    border: '1.5px solid rgba(255,255,255,0.4)',
    borderRadius: '50%',
  }

  const subtitle = isRunning
    ? data.statusNote || 'Running…'
    : (isError || isOff) && data.statusNote
      ? data.statusNote
      : issues.length
        ? issues[0]
        : !visual.available
          ? visual.unavailableReason || 'Not available'
          : visual.hint

  return (
    <div className="group relative" style={{ width: CARD_W, opacity: isOff ? 0.55 : 1 }}>
      <div
        className="relative flex items-center gap-3 overflow-hidden rounded-2xl border bg-[#141518] p-3 pr-10 transition-all duration-200"
        style={{
          borderColor: selected ? '#ff7a17' : isRunning ? `${visual.accent}aa` : isDone ? 'rgba(52,211,153,0.45)' : isError || issues.length ? 'rgba(248,113,113,0.5)' : 'rgba(255,255,255,0.09)',
          borderStyle: isOff ? 'dashed' : 'solid',
          boxShadow: selected
            ? '0 0 0 3px rgba(255,122,23,0.18), 0 16px 40px -18px rgba(0,0,0,0.9)'
            : isRunning
              ? `0 0 0 3px ${visual.accent}22, 0 16px 40px -18px rgba(0,0,0,0.9)`
              : '0 16px 40px -18px rgba(0,0,0,0.9)',
        }}
      >
        {isRunning && <span className="lab-beam pointer-events-none absolute inset-y-0 w-1/3 bg-gradient-to-r from-transparent via-white/[0.05] to-transparent" />}

        {/* App icon */}
        <span
          className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white [&>svg]:h-5 [&>svg]:w-5 [&>svg]:stroke-[2]"
          style={{ background: bubbleFill(visual.accent), boxShadow: `inset 0 1px 0 rgba(255,255,255,0.35), 0 6px 16px -6px ${visual.accent}99` }}
        >
          <BlockIcon name={visual.icon} />
          {visual.isTrigger && (
            <span className="absolute -bottom-1 -right-1 flex h-4 w-4 items-center justify-center rounded-full border-2 border-[#141518] bg-[#111113]">
              <Zap className="h-2 w-2 fill-[#ffc285] text-[#ffc285]" />
            </span>
          )}
        </span>

        <div className="min-w-0 flex-1">
          <p className="truncate text-[11px] font-medium text-gray-500">
            {typeof data.step === 'number' && <span className="text-gray-400">{data.step}. </span>}
            {visual.category}
          </p>
          <p className="truncate text-[14px] leading-tight tracking-tight text-white">{data.name || 'Untitled step'}</p>
          <p className={`truncate text-[11.5px] ${issues.length && !isRunning ? 'text-red-300/80' : isError ? 'text-red-300/80' : 'text-gray-500'}`} title={subtitle}>
            {subtitle}
          </p>
        </div>

        {/* Status / delete */}
        <div className="absolute right-3 top-1/2 -translate-y-1/2">
          {isRunning && (data.statusNote?.startsWith('Retrying') ? <RotateCw className="h-4 w-4 animate-spin text-amber-300" /> : <Loader2 className="h-4 w-4 animate-spin text-[#ffc285]" />)}
          {isDone && (
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-emerald-400 text-black group-hover:hidden">
              <Check className="h-3 w-3 stroke-[3]" />
            </span>
          )}
          {isError && <span className="flex h-5 w-5 items-center justify-center rounded-full bg-red-400 text-[11px] font-bold text-black group-hover:hidden">!</span>}
          {isOff && <span className="flex h-5 w-5 items-center justify-center rounded-full bg-white/10 text-gray-400 group-hover:hidden"><Minus className="h-3 w-3" /></span>}
          {!isRunning && !isDone && !isError && !isOff && issues.length > 0 && (
            <AlertTriangle className="h-4 w-4 text-red-300 group-hover:hidden" aria-label={`${issues.length} problem(s)`} />
          )}
          {!isRunning && (
            <button
              type="button"
              onClick={handleRemove}
              className="nodrag hidden h-6 w-6 items-center justify-center rounded-md text-gray-500 transition-colors hover:bg-red-500/15 hover:text-red-300 group-hover:flex"
              title="Delete this step"
              aria-label="Remove node"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        {/* Handles: top in, bottom out */}
        {!visual.isTrigger && <Handle type="target" position={Position.Top} style={{ ...handleStyle, top: -4 }} />}
        {visual.isCondition ? (
          <>
            <Handle id="true" type="source" position={Position.Bottom} style={{ ...handleStyle, bottom: -4, left: '30%', borderColor: 'rgba(52,211,153,0.8)' }} />
            <Handle id="false" type="source" position={Position.Bottom} style={{ ...handleStyle, bottom: -4, left: '70%', borderColor: 'rgba(248,113,113,0.8)' }} />
          </>
        ) : (
          <Handle type="source" position={Position.Bottom} style={{ ...handleStyle, bottom: -4 }} />
        )}
      </div>

      {/* A condition: one "+" per free exit */}
      {visual.isCondition && (data.freeHandles?.length ?? 0) > 0 && (
        <div className="absolute left-0 right-0 top-full flex">
          {(['true', 'false'] as const).map(h => (
            <div key={h} className="flex flex-1 flex-col items-center" style={{ visibility: data.freeHandles!.includes(h) ? 'visible' : 'hidden' }}>
              <span className="h-5 w-px bg-white/20" />
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  window.dispatchEvent(new CustomEvent('workflow-node-add-next', { detail: { id, handle: h } }))
                }}
                className={`nodrag nopan flex h-7 items-center gap-1 rounded-full border bg-[#151619] px-2 text-[11px] shadow-lg transition-all hover:scale-105 ${h === 'true' ? 'border-emerald-400/40 text-emerald-300 hover:border-emerald-300' : 'border-red-400/40 text-red-300 hover:border-red-300'}`}
                title={h === 'true' ? 'Add a step for Yes' : 'Add a step for No'}
                aria-label={h === 'true' ? 'Add a step for Yes' : 'Add a step for No'}
              >
                <Plus className="h-3 w-3" strokeWidth={2.5} />
                {h === 'true' ? 'Yes' : 'No'}
              </button>
            </div>
          ))}
        </div>
      )}

      {/* "+" below the last step of a branch */}
      {data.isLeaf && !visual.isCondition && (
        <div className="absolute left-1/2 top-full flex -translate-x-1/2 flex-col items-center">
          <span className="h-5 w-px bg-white/20" />
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              window.dispatchEvent(new CustomEvent('workflow-node-add-next', { detail: { id } }))
            }}
            className="nodrag nopan flex h-7 w-7 items-center justify-center rounded-full border border-white/20 bg-[#151619] text-gray-300 shadow-lg transition-all hover:scale-110 hover:border-[#ff7a17] hover:text-[#ffc285]"
            title="Add a step"
            aria-label="Add next step"
          >
            <Plus className="h-3.5 w-3.5" strokeWidth={2.5} />
          </button>
        </div>
      )}
    </div>
  )
}
