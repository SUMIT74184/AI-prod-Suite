'use client'

import { useState } from 'react'
import { EdgeLabelRenderer, EdgeProps, getSmoothStepPath, useReactFlow } from 'reactflow'
import { Plus, X } from 'lucide-react'

export type EdgeRunState = 'idle' | 'flowing' | 'done' | 'skipped'

export const EDGE_COLORS: Record<EdgeRunState, string> = {
  idle: '#505764',
  flowing: 'var(--ws-accent-soft)',
  done: 'rgba(52,211,153,0.7)',
  skipped: 'rgba(var(--ws-line-rgb),0.08)',
}

export default function WorkflowEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  selected,
  data,
}: EdgeProps<{ state?: EdgeRunState; branch?: 'true' | 'false'; editable?: boolean }>) {
  const { setEdges } = useReactFlow()
  const [isHovered, setIsHovered] = useState(false)
  const state = data?.state || 'idle'

  const [edgePath, labelX, labelY] = getSmoothStepPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
    borderRadius: 16,
  })

  const onDelete = (e: React.MouseEvent) => {
    e.stopPropagation()
    setEdges((edges) => edges.filter((edge) => edge.id !== id))
  }

  // Ask the page to insert a step on this connection
  const onInsert = (e: React.MouseEvent) => {
    e.stopPropagation()
    window.dispatchEvent(new CustomEvent('workflow-edge-insert', { detail: { id } }))
  }

  const stroke = isHovered || selected ? 'rgba(var(--ws-line-rgb),0.6)' : EDGE_COLORS[state]

  return (
    <>
      {/* Invisible wider path to make hovering the edge effortless */}
      <path
        d={edgePath}
        fill="none"
        strokeOpacity={0}
        strokeWidth={24}
        className="cursor-pointer pointer-events-auto"
        onMouseEnter={() => setIsHovered(true)}
        onMouseLeave={() => setIsHovered(false)}
      />

      <path
        d={edgePath}
        fill="none"
        pointerEvents="none"
        style={{
          stroke,
          strokeWidth: state === 'idle' ? 1.5 : 2,
          strokeDasharray: state === 'flowing' ? '6 6' : state === 'skipped' ? '3 5' : undefined,
          transition: 'stroke 0.3s',
        }}
      >
        {state === 'flowing' && <animate attributeName="stroke-dashoffset" from="24" to="0" dur="0.6s" repeatCount="indefinite" />}
      </path>

      <EdgeLabelRenderer>
        <div
          style={{
            position: 'absolute',
            transform: `translate(-50%, -50%) translate(${labelX}px,${labelY}px)`,
            pointerEvents: 'all',
          }}
          className="nodrag nopan group/edge z-30 flex h-7 w-7 items-center justify-center"
          onMouseEnter={() => setIsHovered(true)}
          onMouseLeave={() => setIsHovered(false)}
        >
          {data?.branch && (
            <span
              className={`absolute bottom-full left-1/2 mb-1 -translate-x-1/2 rounded-full border px-1.5 font-mono text-[9.5px] uppercase tracking-wider ${data.branch === 'true' ? 'border-emerald-400/30 bg-[var(--ws-surface-0d1a14)] text-emerald-300' : 'border-red-400/30 bg-[var(--ws-surface-1a0f0f)] text-red-300'}`}
            >
              {data.branch === 'true' ? 'Yes' : 'No'}
            </span>
          )}
          {data?.editable !== false && <button
            type="button"
            onClick={onInsert}
            className={`flex h-6 w-6 items-center justify-center rounded-md border border-[#505764] bg-[var(--ws-surface-181a1f)] text-gray-300 shadow-md transition-opacity hover:border-[#a99af4] focus-visible:opacity-100 ${isHovered || selected ? 'opacity-100' : 'opacity-0'}`}
            title="Insert a step here"
            aria-label="Insert step"
          >
            <Plus className="h-3 w-3" strokeWidth={2.5} />
          </button>}
          {data?.editable !== false && <button
            type="button"
            onClick={onDelete}
            className={`absolute left-full top-1/2 ml-1.5 flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded-full border border-[var(--ws-line)]/15 bg-[var(--ws-surface-111113)] text-gray-500 shadow-md transition-all hover:border-red-400 hover:bg-red-500 hover:text-[var(--ws-ink)] ${isHovered || selected ? 'opacity-100' : 'pointer-events-none opacity-0'}`}
            title="Delete this connection"
            aria-label="Delete edge"
          >
            <X className="h-2.5 w-2.5" strokeWidth={2.5} />
          </button>}
        </div>
      </EdgeLabelRenderer>
    </>
  )
}
