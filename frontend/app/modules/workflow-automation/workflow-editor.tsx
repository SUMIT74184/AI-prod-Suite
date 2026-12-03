'use client'

import { confirmAction } from '@/components/feedback/dialogs'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import ReactFlow, {
  Node,
  Edge,
  addEdge,
  Connection,
  useNodesState,
  useEdgesState,
  Background,
  MiniMap,
  type ReactFlowInstance
} from 'reactflow'
import 'reactflow/dist/style.css'
import {
  Plus, Play, Save, Archive, List, Trash2, Loader2, Check, X, ZoomIn, ZoomOut, Maximize2, PanelRight, Zap,
  MousePointerClick, Workflow as WorkflowIcon, AlertTriangle, Rocket, Square, RotateCcw, CornerDownRight,
  FileText, ChevronDown, KeyRound, Download, type LucideIcon
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { ModuleHeader, MonoLabel, StatusDot, Kbd, ui } from '@/components/workspace/kit'
import { SegmentTabs } from '@/components/workspace/review-report'
import { Markdown } from '@/components/workspace/markdown'
import WorkflowNode, { CARD_W } from '@/components/workflow/workflow-node'
import BlockPicker, { type PickerMode, type PickerCategory } from '@/components/workflow/block-picker'
import WorkflowEdge, { type EdgeRunState } from '@/components/workflow/workflow-edge'
import ConfigForm from '@/components/workflow/config-form'
import TriggerPanel from '@/components/workflow/trigger-panel'
import WorkspaceDataDialog from '@/components/workflow/workspace-data-dialog'
import { workflowsApi, followRun, downloadFromApi, WorkflowApiError } from '@/lib/workflows/api'
import {
  ancestors, fromDefinition, initialConfig, newStepId, pickerItems, producesText, RESUME_EXAMPLE, toDefinition,
  topoOrder, visualFor, type PickerItem, type StepData,
} from '@/lib/workflows/graph'
import type { BlockDef, Issue, Run, RunEvent, RunSummary, StepRun, StepStatus, Workflow, WorkflowSummary } from '@/lib/workflows/types'

const nodeTypes = { custom: WorkflowNode }
const edgeTypes = { custom: WorkflowEdge }
const ROW = 184

type LiveStep = { status: StepStatus; note?: string; duration_ms?: number | null; attempt?: number }
type Notice = { tone: 'good' | 'bad' | 'info'; text: string }

const SOURCE_LABEL: Record<string, string> = { editor: 'test', api: 'api', retry: 'retry', webhook: 'webhook', schedule: 'schedule' }

const RUN_TONE: Record<string, 'idle' | 'live' | 'done' | 'error'> = {
  queued: 'live', running: 'live', succeeded: 'done', failed: 'error', cancelled: 'idle',
}

export default function WorkflowEditor() {
  const router = useRouter()
  // ─── Catalog and workflow ───
  const [blocks, setBlocks] = useState<BlockDef[]>([])
  const blockByType = useMemo(() => Object.fromEntries(blocks.map(b => [b.type, b])), [blocks])
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([])
  const [canEdit, setCanEdit] = useState(true)
  const [wf, setWf] = useState<Workflow | null>(null)            // null: new, not saved yet
  const [workflowName, setWorkflowName] = useState('Untitled workflow')
  const [nodes, setNodes, onNodesChange] = useNodesState<StepData>([])
  const [edges, setEdges, onEdgesChange] = useEdgesState([])
  const [saved, setSaved] = useState({ json: '', name: '' })
  const [saving, setSaving] = useState(false)
  const [busy, setBusy] = useState<null | 'publish' | 'run'>(null)
  const [issues, setIssues] = useState<Issue[]>([])
  const [notice, setNotice] = useState<Notice | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  // ─── Runs ───
  const [run, setRun] = useState<Run | null>(null)
  const [live, setLive] = useState<Record<string, LiveStep>>({})
  const [runLog, setRunLog] = useState<RunEvent[]>([])
  const [history, setHistory] = useState<RunSummary[]>([])
  const [stepDetail, setStepDetail] = useState<StepRun | null>(null)
  const [inputDialog, setInputDialog] = useState<string | null>(null)   // workflow id waiting for input
  const [runTarget, setRunTarget] = useState<'draft' | 'published'>('draft')
  const [dataDialog, setDataDialog] = useState(false)
  const [secretNames, setSecretNames] = useState<string[]>([])
  const stopFollow = useRef<(() => void) | null>(null)

  // ─── Studio UI ───
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [panelTab, setPanelTab] = useState<'inspector' | 'run'>('inspector')
  const [picker, setPicker] = useState<{ mode: PickerMode; from?: string; handle?: 'true' | 'false'; edgeId?: string } | null>(null)
  const [panelOpen, setPanelOpen] = useState(false)
  const [rfInstance, setRfInstance] = useState<ReactFlowInstance | null>(null)
  const rfRef = useRef<ReactFlowInstance | null>(null)
  rfRef.current = rfInstance

  const definition = useMemo(() => toDefinition(nodes, edges), [nodes, edges])
  const definitionJson = useMemo(() => JSON.stringify(definition), [definition])
  const dirty = definitionJson !== saved.json || workflowName !== saved.name
  const selectedNode = nodes.find(n => n.id === selectedId) ?? null
  const triggerNode = nodes.find(n => blockByType[n.data.blockType]?.kind === 'trigger')
  const runActive = run?.status === 'queued' || run?.status === 'running'

  const flash = useCallback((n: Notice) => {
    setNotice(n)
    if (n.tone !== 'bad') setTimeout(() => setNotice(cur => (cur === n ? null : cur)), 4000)
  }, [])

  // ─── Loading ───
  const setUrl = (workflowId: string | null, runId?: string | null) => {
    const q = new URLSearchParams()
    if (workflowId) q.set('workflow', workflowId)
    else q.set('new', '1')
    if (runId) q.set('run', runId)
    window.history.replaceState(null, '', `${window.location.pathname}${q.toString() ? `?${q}` : ''}`)
  }

  const refreshList = useCallback(async () => {
    const res = await workflowsApi.list()
    setWorkflows(res.items)
    setCanEdit(res.can_edit)
    return res.items
  }, [])

  const refreshSecrets = () => {
    workflowsApi.secrets().then(r => setSecretNames(r.items.map(i => i.name))).catch(() => setSecretNames([]))
  }

  const resetRun = () => {
    stopFollow.current?.()
    stopFollow.current = null
    setRun(null)
    setLive({})
    setRunLog([])
    setStepDetail(null)
  }

  const loadIntoCanvas = (w: Workflow | null, name: string, def = w?.definition) => {
    const { nodes: n, edges: e } = fromDefinition(def ?? { schema_version: 1, nodes: [], edges: [] })
    setNodes(n)
    setEdges(e)
    setWf(w)
    setWorkflowName(name)
    setSaved({ json: JSON.stringify(toDefinition(n, e)), name })
    setIssues([])
    setSelectedId(null)
    resetRun()
    setTimeout(() => rfRef.current?.fitView({ padding: 0.2, maxZoom: 1, duration: 300 }), 60)
  }

  const openWorkflow = async (id: string, runId?: string | null) => {
    const w = await workflowsApi.get(id)
    loadIntoCanvas(w, w.name)
    setUrl(w.id, runId)
    workflowsApi.runs(w.id).then(r => setHistory(r.items)).catch(() => setHistory([]))
    if (runId) attachRun(runId)
  }

  const startNew = () => {
    loadIntoCanvas(null, 'Untitled workflow')
    setHistory([])
    setUrl(null)
  }

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const [catalog] = await Promise.all([workflowsApi.blocks(), refreshList()])
        if (cancelled) return
        setBlocks(catalog)
        refreshSecrets()
        const params = new URLSearchParams(window.location.search)
        const wanted = params.get('workflow')
        if (wanted) await openWorkflow(wanted, params.get('run'))
        else startNew()
        if (params.get('panel') === 'run') {
          setPanelTab('run')
          setPanelOpen(true)
        }
      } catch (e) {
        if (!cancelled) setLoadError(e instanceof Error ? e.message : 'Could not load workflows')
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
      stopFollow.current?.()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Check the canvas as you edit (debounced), so problems show on the steps before you run
  useEffect(() => {
    if (!wf || loading) return
    const t = setTimeout(() => {
      workflowsApi.validate(wf.id, definition).then(r => setIssues(r.errors)).catch(() => {})
    }, 700)
    return () => clearTimeout(t)
  }, [wf, definitionJson, loading]) // eslint-disable-line react-hooks/exhaustive-deps

  // ─── Saving and publishing ───
  const save = async (): Promise<Workflow | null> => {
    if (!canEdit) return wf
    setSaving(true)
    try {
      const w = wf
        ? await workflowsApi.save(wf.id, { name: workflowName, definition, updated_at: wf.updated_at })
        : await workflowsApi.create(workflowName, definition)
      setWf(w)
      setSaved({ json: definitionJson, name: workflowName })
      if (!wf) setUrl(w.id)
      refreshList().catch(() => {})
      return w
    } catch (e) {
      if (e instanceof WorkflowApiError && e.issues.length) setIssues(e.issues)
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not save' })
      return null
    } finally {
      setSaving(false)
    }
  }

  const handleSave = async () => {
    if (await save()) flash({ tone: 'good', text: 'Saved' })
  }

  const handlePublish = async () => {
    setBusy('publish')
    try {
      const w = dirty || !wf ? await save() : wf
      if (!w) return
      const res = await workflowsApi.publish(w.id)
      setWf(await workflowsApi.get(w.id))
      refreshList().catch(() => {})
      flash({ tone: 'good', text: res.created ? `Published version ${res.version}` : `Version ${res.version} is already up to date` })
    } catch (e) {
      if (e instanceof WorkflowApiError && e.issues.length) {
        setIssues(e.issues)
        setSelectedId(null)
        setPanelTab('inspector')
        setPanelOpen(true)
      }
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not publish' })
    } finally {
      setBusy(null)
    }
  }

  const handleArchive = async () => {
    if (!wf) return
    if (!(await confirmAction(`Archive “${wf.name}”? Its triggers will be disabled and its run history kept.${dirty ? " Unsaved changes will be discarded." : ""}`))) return
    try {
      await workflowsApi.archive(wf.id)
      router.push('/modules/workflow-automation')
    } catch (e) {
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not archive' })
    }
  }

  const switchTo = async (value: string) => {
    if (dirty && !(await confirmAction('Discard your unsaved changes?'))) return
    if (value === '__new') return startNew()
    if (value === '__example') {
      loadIntoCanvas(null, 'Resume pipeline', RESUME_EXAMPLE)
      setSaved({ json: '', name: '' })   // unsaved until you press Save
      setHistory([])
      setUrl(null)
      return
    }
    try {
      await openWorkflow(value)
    } catch (e) {
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not open the workflow' })
    }
  }

  const showLibrary = async () => {
    if (dirty && !(await confirmAction('Discard your unsaved changes and return to all workflows?'))) return
    router.push('/modules/workflow-automation')
  }

  // Warn before closing or reloading an unsaved draft.
  useEffect(() => {
    if (!dirty || !canEdit) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty, canEdit])

  // Ctrl/Cmd+S saves
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        handleSave()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // ─── Running ───
  const applyEvent = (ev: RunEvent) => {
    setRunLog(log => [...log, ev])
    const set = (id: string | null, s: LiveStep) => id && setLive(cur => ({ ...cur, [id]: { ...cur[id], ...s } }))
    switch (ev.type) {
      case 'run.queued':
        for (const id of (ev.reused as string[] | undefined) ?? []) set(id, { status: 'succeeded', note: 'Reused from the earlier run' })
        break
      case 'step.started':
        set(ev.node_id, { status: 'running', attempt: ev.attempt, note: (ev.attempt ?? 1) > 1 ? `Retrying (attempt ${ev.attempt})` : undefined })
        break
      case 'step.succeeded':
        set(ev.node_id, { status: 'succeeded', note: ev.preview || 'Done', duration_ms: ev.duration_ms })
        break
      case 'step.failed':
        set(ev.node_id, ev.will_retry
          ? { status: 'running', note: `Retrying: ${ev.error}` }
          : { status: 'failed', note: ev.error, duration_ms: ev.duration_ms })
        break
      case 'step.skipped':
        set(ev.node_id, { status: 'skipped', note: 'Skipped: an earlier step failed' })
        break
      case 'step.cancelled':
        set(ev.node_id, { status: 'cancelled', note: 'Cancelled' })
        break
    }
  }

  const attachRun = async (runId: string) => {
    resetRun()
    setPanelTab('run')
    setPanelOpen(true)
    try {
      const r = await workflowsApi.run(runId)
      setRun(r)
      setUrl(r.workflow_id, r.id)
      const finish = async () => {
        const fresh = await workflowsApi.run(runId)
        setRun(fresh)
        setLive(cur => {
          const next = { ...cur }
          for (const s of fresh.steps) next[s.node_id] = { ...next[s.node_id], status: s.status, duration_ms: s.duration_ms, note: next[s.node_id]?.note ?? s.error ?? undefined }
          return next
        })
        workflowsApi.runs(fresh.workflow_id).then(h => setHistory(h.items)).catch(() => {})
        refreshList().catch(() => {})
      }
      stopFollow.current = followRun(runId, ev => {
        applyEvent(ev)
        if (ev.type === 'run.started') setRun(cur => (cur ? { ...cur, status: 'running' } : cur))
        if (['run.succeeded', 'run.failed', 'run.cancelled'].includes(ev.type)) finish()
      }, { onGiveUp: finish })
    } catch (e) {
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not open the run' })
    }
  }

  const startRun = async (workflowId: string, input: Record<string, unknown>, extra: { from_node?: string; reuse_run_id?: string } = {}) => {
    setBusy('run')
    try {
      const version = runTarget === 'published' && wf?.published_version && !extra.from_node ? wf.published_version : 'draft'
      const res = await workflowsApi.startRun(workflowId, { version, input, ...extra })
      await attachRun(res.run_id)
      workflowsApi.runs(workflowId).then(h => setHistory(h.items)).catch(() => {})
    } catch (e) {
      if (e instanceof WorkflowApiError && e.issues.length) setIssues(e.issues)
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not start the run' })
    } finally {
      setBusy(null)
    }
  }

  const handleRun = async (fromNode?: string) => {
    if (busy || runActive || nodes.length === 0) return
    const w = (dirty || !wf) && !(runTarget === 'published' && wf?.published_version && !fromNode) ? await save() : wf
    if (!w) return
    const check = runTarget === 'published' && w.published_version && !fromNode ? null : await workflowsApi.validate(w.id).catch(() => null)
    if (check && !check.valid) {
      setIssues(check.errors)
      setSelectedId(null)
      setPanelTab('inspector')
      setPanelOpen(true)
      flash({ tone: 'bad', text: `Fix ${check.errors.length} problem${check.errors.length > 1 ? 's' : ''} before running` })
      return
    }
    if (fromNode && run) return startRun(w.id, {}, { from_node: fromNode, reuse_run_id: run.id })
    const trigger = triggerNode?.data
    const fields = (trigger?.config.fields as unknown[] | undefined) ?? []
    if (trigger?.blockType === 'trigger.file_upload' || trigger?.blockType === 'trigger.webhook' ||
        (trigger?.blockType === 'trigger.manual' && fields.length > 0)) {
      setInputDialog(w.id)
      return
    }
    startRun(w.id, {})
  }

  const handleCancel = async () => {
    if (!run) return
    try {
      await workflowsApi.cancel(run.id)
      flash({ tone: 'info', text: 'Stopping the run…' })
    } catch (e) {
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not cancel' })
    }
  }

  const handleRetry = async () => {
    if (!run) return
    try {
      const res = await workflowsApi.retry(run.id)
      await attachRun(res.run_id)
    } catch (e) {
      flash({ tone: 'bad', text: e instanceof Error ? e.message : 'Could not retry' })
    }
  }

  const openStep = async (nodeId: string) => {
    if (!run) return
    try {
      setStepDetail(await workflowsApi.step(run.id, nodeId))
    } catch {
      setStepDetail(null)
    }
  }

  // ─── Editing ───
  const handleDeleteNode = useCallback((nodeId: string) => {
    setNodes(nds => nds.filter(n => n.id !== nodeId))
    setEdges(eds => eds.filter(e => e.source !== nodeId && e.target !== nodeId))
    setSelectedId(cur => (cur === nodeId ? null : cur))
  }, [setNodes, setEdges])

  useEffect(() => {
    const onRemove = (e: Event) => {
      const id = (e as CustomEvent<{ id: string }>).detail?.id
      if (id && canEdit) handleDeleteNode(id)
    }
    window.addEventListener('workflow-node-remove', onRemove)
    return () => window.removeEventListener('workflow-node-remove', onRemove)
  }, [handleDeleteNode, canEdit])

  const onConnect = useCallback((connection: Connection) => {
    const handle = connection.sourceHandle ? `:${connection.sourceHandle}` : ''
    setEdges(eds => addEdge({ ...connection, id: `e${connection.source}${handle}-${connection.target}`, type: 'custom' }, eds))
  }, [setEdges])

  const updateStep = (id: string, patch: Partial<StepData>) => {
    setNodes(nds => nds.map(n => (n.id === id ? { ...n, data: { ...n.data, ...patch } } : n)))
  }

  const openPicker = (opts: { from?: string; handle?: 'true' | 'false'; edgeId?: string; triggersOnly?: boolean } = {}) => {
    if (!canEdit) return
    const nameOf = (nodeId?: string) => nodes.find(n => n.id === nodeId)?.data.name || 'previous step'
    let mode: PickerMode = { kind: 'any' }
    if (opts.triggersOnly) mode = { kind: 'trigger' }
    else if (opts.edgeId) {
      const edge = edges.find(e => e.id === opts.edgeId)
      mode = { kind: 'between', from: nameOf(edge?.source), to: nameOf(edge?.target) }
    } else if (opts.from) mode = { kind: 'after', label: `${nameOf(opts.from)}${opts.handle ? ` (${opts.handle === 'true' ? 'Yes' : 'No'})` : ''}` }
    setPicker({ mode, from: opts.from, handle: opts.handle, edgeId: opts.edgeId })
  }

  const addBlock = (item: PickerItem) => {
    const block = blockByType[item.blockType]
    if (!block) return
    const newId = newStepId(item.label, nodes.map(n => n.id))
    let position = { x: 0, y: 0 }
    const newEdges: Edge[] = []
    let replacedEdge: string | undefined
    let shiftFromY: number | null = null
    let parentId: string | undefined

    if (picker?.edgeId) {
      // Insert between two steps: take the lower step's slot and push everything below down
      const edge = edges.find(e => e.id === picker.edgeId)
      const src = nodes.find(n => n.id === edge?.source)
      const tgt = nodes.find(n => n.id === edge?.target)
      if (edge && src && tgt) {
        parentId = src.id
        position = { ...tgt.position }
        shiftFromY = tgt.position.y
        replacedEdge = edge.id
        // Keep the condition exit the edge came from; a new condition continues on Yes
        const inHandle = edge.sourceHandle ?? null
        const outHandle = block.type === 'logic.condition' ? 'true' : null
        newEdges.push(
          { id: `e${src.id}${inHandle ? `:${inHandle}` : ''}-${newId}`, source: src.id, sourceHandle: inHandle, target: newId, type: 'custom' },
          { id: `e${newId}${outHandle ? `:${outHandle}` : ''}-${tgt.id}`, source: newId, sourceHandle: outHandle, target: tgt.id, type: 'custom' }
        )
      }
    } else if (picker?.from) {
      // Append below a step (side by side if it already has children)
      const src = nodes.find(n => n.id === picker.from)
      if (src) {
        parentId = src.id
        const handle = picker.handle ?? null
        if (handle) {
          // Yes goes down-left, No down-right
          position = { x: src.position.x + (handle === 'true' ? -160 : 160), y: src.position.y + ROW }
        } else {
          const siblings = edges.filter(e => e.source === src.id).length
          position = { x: src.position.x + siblings * 300, y: src.position.y + ROW }
        }
        newEdges.push({ id: `e${src.id}${handle ? `:${handle}` : ''}-${newId}`, source: src.id, sourceHandle: handle, target: newId, type: 'custom' })
      }
    } else if (nodes.length > 0) {
      const ys = nodes.map(n => n.position.y)
      const lowest = nodes.reduce((a, n) => (n.position.y > a.position.y ? n : a))
      position = block.kind === 'trigger' ? { x: 0, y: Math.min(...ys) - ROW } : { x: lowest.position.x, y: lowest.position.y + ROW }
    }

    const parent = nodes.find(n => n.id === parentId)
    const parentBlock = parent ? blockByType[parent.data.blockType] : undefined
    const config = initialConfig(block, item.preset, parent && {
      id: parent.id, isTrigger: parentBlock?.kind === 'trigger', textOutput: producesText(parentBlock, parent.data.config),
    })
    const newNode: Node<StepData> = { id: newId, type: 'custom', position, data: { blockType: block.type, name: item.label, config } }
    setNodes(nds => {
      const shifted = shiftFromY === null ? nds : nds.map(n => (n.position.y >= shiftFromY! ? { ...n, position: { ...n.position, y: n.position.y + ROW } } : n))
      return [...shifted, newNode]
    })
    setEdges(eds => [...eds.filter(e => e.id !== replacedEdge), ...newEdges])
    setPicker(null)
    setSelectedId(newId)
    setPanelTab('inspector')
    setPanelOpen(true)
    setTimeout(() => rfInstance?.fitView({ padding: 0.2, maxZoom: 1, duration: 400 }), 50)
  }

  // "+" buttons on steps and connections ask for the dialog
  useEffect(() => {
    const onAddNext = (e: Event) => {
      const detail = (e as CustomEvent<{ id: string; handle?: 'true' | 'false' }>).detail
      if (detail?.id) openPicker({ from: detail.id, handle: detail.handle })
    }
    const onInsert = (e: Event) => {
      const id = (e as CustomEvent<{ id: string }>).detail?.id
      if (id) openPicker({ edgeId: id })
    }
    window.addEventListener('workflow-node-add-next', onAddNext)
    window.addEventListener('workflow-edge-insert', onInsert)
    return () => {
      window.removeEventListener('workflow-node-add-next', onAddNext)
      window.removeEventListener('workflow-edge-insert', onInsert)
    }
  })

  // ─── Derived display ───
  const pickerCategories: PickerCategory[] = useMemo(() => {
    const items = pickerItems(blocks)
    return [
      { title: 'Triggers', type: 'input', items: items.filter(i => i.kind === 'trigger') },
      { title: 'Processing', type: 'process', items: items.filter(i => i.kind === 'ai' || i.kind === 'data' || i.kind === 'logic') },
      { title: 'Actions', type: 'output', items: items.filter(i => i.kind === 'action' || i.kind === 'output') },
    ]
  }, [blocks])

  const order = useMemo(() => topoOrder(nodes.map(n => n.id), edges), [nodes, edges])
  const issuesByNode = useMemo(() => {
    const out: Record<string, Issue[]> = {}
    for (const i of issues) if (i.node_id) (out[i.node_id] ||= []).push(i)
    return out
  }, [issues])
  const globalIssues = issues.filter(i => !i.node_id || !nodes.some(n => n.id === i.node_id))

  const displayNodes = nodes.map(n => {
    const step = live[n.id]
    return {
      ...n,
      draggable: canEdit,
      data: {
        ...n.data,
        visual: visualFor(blockByType[n.data.blockType], n.data.config),
        status: step?.status ?? 'idle',
        statusNote: step?.note,
        durationMs: step?.duration_ms,
        editable: canEdit,
        issues: (issuesByNode[n.id] ?? []).map(i => i.message),
        step: order.indexOf(n.id) + 1,
        isLeaf: canEdit && !edges.some(e => e.source === n.id),
        freeHandles: canEdit && n.data.blockType === 'logic.condition'
          ? (['true', 'false'] as const).filter(h => !edges.some(e => e.source === n.id && e.sourceHandle === h))
          : [],
      },
    }
  })

  const displayEdges = edges.map(e => {
    const src = live[e.source]?.status
    const tgt = live[e.target]?.status
    const state: EdgeRunState = tgt === 'skipped' ? 'skipped'
      : src === 'succeeded' && tgt === 'running' ? 'flowing' : src === 'succeeded' && tgt === 'succeeded' ? 'done' : 'idle'
    const branch = e.sourceHandle === 'true' || e.sourceHandle === 'false' ? e.sourceHandle : undefined
    return { ...e, type: 'custom', animated: false, data: { ...e.data, state, branch, editable: canEdit } }
  })

  const runSteps = run ? topoOrder(run.definition.nodes.map(n => n.id), run.definition.edges) : []
  const doneCount = runSteps.filter(id => ['succeeded', 'failed', 'skipped', 'cancelled'].includes(live[id]?.status ?? '')).length
  const progress = runSteps.length ? doneCount / runSteps.length : 0

  // References a step can use in its templates: the trigger, upstream steps, the run
  const referencesFor = (nodeId: string): string[] => {
    const up = ancestors(nodeId, edges)
    const refs: string[] = []
    for (const id of order) {
      if (!up.has(id)) continue
      const n = nodes.find(x => x.id === id)!
      const block = blockByType[n.data.blockType]
      if (block?.kind === 'trigger') {
        const fields = (n.data.config.fields as { name: string }[] | undefined)
        if (block.type === 'trigger.manual') refs.push(...(fields ?? []).map(f => `trigger.${f.name}`))
        else refs.push(...Object.keys(block.output_schema.properties ?? {}).map(k => `trigger.${k}`))
        continue
      }
      const preset = block?.presets.find(p => p.key === n.data.config.preset)
      if (block?.type === 'ai.prompt' || block?.type === 'ai.library_prompt') {
        if (producesText(block, n.data.config)) refs.push(`steps.${id}.output.text`)
        else if (preset?.shape && typeof preset.shape === 'object') refs.push(...Object.keys(preset.shape).map(k => `steps.${id}.output.${k}`))
        else refs.push(`steps.${id}.output`)
      } else if (block?.output_schema.properties) {
        refs.push(...Object.keys(block.output_schema.properties).map(k => `steps.${id}.output.${k}`))
      } else refs.push(`steps.${id}.output`)
    }
    return [...refs, 'run.id']
  }

  const lastRunHere = run && wf && run.workflow_id === wf.id && !runActive ? run : null

  // ─── Render ───
  return (
    <div className="flex h-full flex-col overflow-hidden bg-[var(--ws-surface-0a0a0a)]">
      <ModuleHeader
        index="M.05"
        section="Automation"
        title="Workflow"
        accent="Canvas"
        description="Start with a trigger · add steps with + · run it once to test · publish when it works"
        actions={
          <>
            <button onClick={showLibrary} className={ui.btnOutline}>
              <List className="h-4 w-4" /> All workflows
            </button>
            <button onClick={handleSave} disabled={!canEdit || saving || (!dirty && !!wf)} className={ui.btnOutline}>
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
              {dirty || !wf ? 'Save' : 'Saved'}
            </button>
            <button onClick={handlePublish} disabled={!canEdit || busy !== null || nodes.length === 0} className={ui.btnOutline} title="Freeze this draft as a new version">
              {busy === 'publish' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Rocket className="h-3.5 w-3.5" />}
              Publish{wf?.published_version ? ` · v${wf.published_version}` : ''}
            </button>
            <button onClick={() => setDataDialog(true)} className={ui.btnOutline} title="Workspace secrets and tables">
              <KeyRound className="h-3.5 w-3.5" />
              Secrets & tables
            </button>
            <button onClick={handleArchive} disabled={!canEdit || !wf} className={ui.btnDanger}>
              <Archive className="h-3.5 w-3.5" />
              Archive
            </button>
          </>
        }
      />

      <div className="flex min-h-0 flex-1 gap-3 p-3">
        <section className="ws-flow relative min-w-0 flex-1 overflow-hidden rounded-2xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-surface-101216)]">

          {/* Floating title + workflow switcher */}
          <div className="absolute left-4 top-4 z-10 flex items-center gap-2 rounded-lg border border-[var(--ws-line)]/[0.1] bg-[var(--ws-surface-181a1f)]/95 py-1.5 pl-3 pr-1.5 shadow-lg backdrop-blur">
            <WorkflowIcon className="h-3.5 w-3.5 text-[var(--ws-accent-soft)]" />
            <input
              value={workflowName}
              onChange={e => setWorkflowName(e.target.value)}
              disabled={!canEdit}
              className="w-40 bg-transparent text-[13px] text-[var(--ws-ink)] outline-none"
              aria-label="Workflow name"
            />
            {dirty && canEdit && <span className="h-1.5 w-1.5 rounded-full bg-[var(--ws-accent-soft)]" title="Unsaved changes" />}
            <label className="relative flex h-6 items-center rounded-full bg-[var(--ws-overlay)]/[0.05] pl-2 pr-6 font-mono text-[10px] text-gray-400 hover:text-[var(--ws-ink)]">
              {workflows.length} saved
              <ChevronDown className="pointer-events-none absolute right-1.5 h-3 w-3" />
              <select
                value={wf?.id ?? ''}
                onChange={e => switchTo(e.target.value)}
                className="absolute inset-0 cursor-pointer opacity-0"
                aria-label="Open a workflow"
              >
                {!wf && <option value="">{workflowName} (unsaved)</option>}
                {workflows.map(w => <option key={w.id} value={w.id}>{w.name}{w.published_version ? ` · v${w.published_version}` : ' · draft'}</option>)}
                {canEdit && <option value="__new">+ New workflow</option>}
                {canEdit && <option value="__example">+ New from the resume example</option>}
              </select>
            </label>
          </div>

          {/* Floating toolbar */}
          <div className="absolute right-4 top-16 z-10 flex items-center gap-0.5 rounded-lg border border-[var(--ws-line)]/[0.1] bg-[var(--ws-surface-181a1f)]/95 p-1 shadow-lg backdrop-blur xl:top-4">
            {canEdit && (
              <>
                <button
                  onClick={() => openPicker()}
                  className="flex h-7 items-center gap-1.5 rounded-md bg-[var(--ws-button)] pl-2 pr-3 text-[12.5px] font-medium text-[var(--ws-button-foreground)] transition-colors hover:bg-[var(--ws-accent-soft)]"
                >
                  <Plus className="h-3.5 w-3.5" strokeWidth={2.5} />
                  Add step
                </button>
                <span className="mx-0.5 h-4 w-px bg-[var(--ws-overlay)]/10" />
              </>
            )}
            <CanvasButton icon={ZoomOut} label="Zoom out" onClick={() => rfInstance?.zoomOut()} />
            <CanvasButton icon={ZoomIn} label="Zoom in" onClick={() => rfInstance?.zoomIn()} />
            <CanvasButton icon={Maximize2} label="Fit view" onClick={() => rfInstance?.fitView({ padding: 0.2, maxZoom: 1, duration: 400 })} />
            <span className="mx-0.5 h-4 w-px bg-[var(--ws-overlay)]/10" />
            <CanvasButton icon={PanelRight} label={panelOpen ? 'Hide panel' : 'Show panel'} onClick={() => setPanelOpen(o => !o)} active={panelOpen} />
          </div>

          {/* Notices and problems */}
          <div className="absolute left-1/2 top-16 z-20 flex -translate-x-1/2 flex-col items-center gap-2">
            {notice && (
              <div className={cn('flex max-w-[460px] items-center gap-2 rounded-full border px-3.5 py-1.5 text-[12.5px] backdrop-blur animate-in fade-in slide-in-from-top-1',
                notice.tone === 'good' && 'border-emerald-400/30 bg-emerald-500/10 text-emerald-200',
                notice.tone === 'bad' && 'border-red-400/30 bg-red-500/10 text-red-200',
                notice.tone === 'info' && 'border-[var(--ws-line)]/10 bg-[var(--ws-surface-0a0a0b)]/90 text-gray-200')}>
                {notice.tone === 'good' ? <Check className="h-3.5 w-3.5" /> : notice.tone === 'bad' ? <AlertTriangle className="h-3.5 w-3.5" /> : <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span className="truncate">{notice.text}</span>
                <button onClick={() => setNotice(null)} className="opacity-60 hover:opacity-100" aria-label="Dismiss"><X className="h-3 w-3" /></button>
              </div>
            )}
            {issues.length > 0 && !notice && (
              <button
                onClick={() => { setSelectedId(null); setPanelTab('inspector'); setPanelOpen(true) }}
                className="flex items-center gap-1.5 rounded-full border border-red-400/25 bg-[var(--ws-surface-0a0a0b)]/90 px-3 py-1 text-[12px] text-red-200 backdrop-blur hover:border-red-400/50"
              >
                <AlertTriangle className="h-3.5 w-3.5" />
                {issues.length} problem{issues.length > 1 ? 's' : ''} to fix before running
              </button>
            )}
          </div>

          <ReactFlow
            nodes={displayNodes}
            edges={displayEdges}
            onNodesChange={canEdit ? onNodesChange : undefined}
            onEdgesChange={canEdit ? onEdgesChange : undefined}
            onConnect={canEdit ? onConnect : undefined}
            nodesConnectable={canEdit}
            onNodeClick={(_e, n) => { setSelectedId(n.id); setPanelTab('inspector'); setPanelOpen(true) }}
            onPaneClick={() => setSelectedId(null)}
            onInit={setRfInstance}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            fitView
            fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
            connectionLineStyle={{ stroke: 'var(--ws-accent)', strokeWidth: 1.5 }}
            proOptions={{ hideAttribution: true }}
          >
            <Background color="#343943" gap={20} size={1} />
            <MiniMap
              style={{ background: '#0c0d0f', border: '1px solid rgba(var(--ws-line-rgb),0.08)', borderRadius: 12, width: 150, height: 96 }}
              nodeColor={(n) => (n.data as StepData)?.visual?.accent ?? '#c4b5fd'}
              nodeBorderRadius={4}
              maskColor="rgba(10,10,10,0.75)"
            />
          </ReactFlow>

          {/* Run dock */}
          <div className="absolute bottom-4 left-4 z-10 flex items-center gap-3 rounded-full border border-[var(--ws-line)]/[0.08] bg-[var(--ws-surface-0a0a0b)]/90 py-1.5 pl-1.5 pr-5 shadow-[0_20px_50px_-20px_rgba(0,0,0,0.9)] backdrop-blur">
            {runActive ? (
              <button
                onClick={handleCancel}
                className="relative flex h-12 w-12 items-center justify-center rounded-full border border-red-400/40 bg-red-500/10 text-red-200 transition-transform hover:scale-105"
                title="Stop the run"
                aria-label="Stop the run"
              >
                <Square className="h-4 w-4 fill-current" />
              </button>
            ) : (
              <button
                onClick={() => handleRun()}
                disabled={!canEdit || busy !== null || nodes.length === 0}
                className="relative flex h-12 w-12 items-center justify-center rounded-full bg-gradient-to-br from-[var(--ws-accent-soft)] to-[var(--ws-accent)] text-[var(--ws-button-foreground)] shadow-[0_0_30px_-4px_rgba(var(--ws-accent-rgb),0.7)] transition-transform hover:scale-105 disabled:cursor-not-allowed disabled:from-[var(--ws-line)]/10 disabled:to-[var(--ws-line)]/5 disabled:text-gray-500 disabled:shadow-none"
                title="Run the draft once"
                aria-label="Run once"
              >
                {busy === 'run' ? <Loader2 className="h-5 w-5 animate-spin" /> : <Play className="ml-0.5 h-5 w-5 fill-current" />}
              </button>
            )}
            <div className="min-w-[150px]">
              <p className="flex items-center gap-2 text-[13.5px] text-[var(--ws-ink)]">
                {run?.status === 'queued' ? 'Waiting for a worker…' : runActive ? 'Running…' : run ? `Last run ${run.status}` : 'Run once'}
                {wf?.published_version && !runActive && (
                  <select
                    value={runTarget}
                    onChange={e => setRunTarget(e.target.value as 'draft' | 'published')}
                    className="rounded-full border border-[var(--ws-line)]/10 bg-transparent px-1.5 py-0.5 font-mono text-[10px] text-gray-400 outline-none hover:text-[var(--ws-ink)]"
                    aria-label="What to run"
                  >
                    <option value="draft">draft</option>
                    <option value="published">v{wf.published_version}</option>
                  </select>
                )}
              </p>
              <div className="mt-1 flex items-center gap-2">
                <div className="h-1 flex-1 overflow-hidden rounded-full bg-[var(--ws-overlay)]/[0.07]">
                  <div className={cn('h-full rounded-full transition-all duration-500', run?.status === 'failed' ? 'bg-red-400' : 'bg-gradient-to-r from-[var(--ws-accent-soft)] to-[var(--ws-accent)]')} style={{ width: `${progress * 100}%` }} />
                </div>
                <span className="font-mono text-[10px] tabular-nums text-gray-500">{doneCount}/{runSteps.length || nodes.length}</span>
              </div>
            </div>
            {run?.status === 'succeeded' && (
              <button onClick={() => { setPanelTab('run'); setPanelOpen(true) }} className="flex items-center gap-1.5 border-l border-[var(--ws-line)]/10 pl-3 text-[12px] text-emerald-300 hover:text-emerald-200">
                <Check className="h-3.5 w-3.5" /> See result
              </button>
            )}
            {run?.status === 'failed' && (
              <button onClick={handleRetry} className="flex items-center gap-1.5 border-l border-[var(--ws-line)]/10 pl-3 text-[12px] text-red-300 hover:text-red-200">
                <RotateCcw className="h-3.5 w-3.5" /> Retry from the failed step
              </button>
            )}
          </div>

          {loading && (
            <div className="absolute inset-0 z-30 flex items-center justify-center bg-[var(--ws-surface-0b0b0c)]/70">
              <Loader2 className="h-5 w-5 animate-spin text-gray-500" />
            </div>
          )}
          {loadError && (
            <div className="absolute inset-0 z-30 flex flex-col items-center justify-center gap-2 bg-[var(--ws-surface-0b0b0c)]/90 text-center">
              <AlertTriangle className="h-5 w-5 text-red-300" />
              <p className="text-[13.5px] text-[var(--ws-ink)]">Couldn’t load workflows</p>
              <p className="max-w-sm text-[12.5px] text-gray-500">{loadError}</p>
            </div>
          )}

          {!loading && nodes.length === 0 && (
            <div className="pointer-events-none absolute inset-0 z-10 flex flex-col items-center justify-center">
              <button
                onClick={() => openPicker({ triggersOnly: true })}
                disabled={!canEdit}
                className="group pointer-events-auto flex items-center gap-3 rounded-2xl border-2 border-dashed border-[var(--ws-accent-soft)]/40 bg-[var(--ws-accent)]/[0.04] p-3 pr-6 text-left transition-all hover:border-[var(--ws-accent)] hover:bg-[var(--ws-accent)]/[0.08] hover:shadow-[0_0_50px_-12px_rgba(var(--ws-accent-rgb),0.6)]"
                style={{ width: CARD_W + 36 }}
                aria-label="Add a trigger"
              >
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-dashed border-[var(--ws-accent-soft)]/50 text-[var(--ws-accent-soft)] transition-transform group-hover:scale-105">
                  <Zap className="h-5 w-5" />
                </span>
                <span>
                  <span className="block text-[11px] font-medium text-gray-500">1. Trigger</span>
                  <span className="block text-[14px] tracking-tight text-[var(--ws-ink)]">Choose a trigger</span>
                  <span className="block text-[11.5px] text-gray-500">An event that starts your workflow</span>
                </span>
              </button>
              <span className="h-8 w-px bg-[var(--ws-overlay)]/15" />
              <div className="flex items-center gap-3 rounded-2xl border-2 border-dashed border-[var(--ws-line)]/10 p-3 opacity-60" style={{ width: CARD_W + 36 }}>
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-dashed border-[var(--ws-line)]/20 text-gray-500">
                  <Plus className="h-5 w-5" />
                </span>
                <span>
                  <span className="block text-[11px] font-medium text-gray-600">2. Action</span>
                  <span className="block text-[14px] tracking-tight text-gray-300">Add an action</span>
                  <span className="block text-[11.5px] text-gray-600">An event your workflow performs after it starts</span>
                </span>
              </div>
              {canEdit && (
                <button
                  onClick={() => switchTo('__example')}
                  className="pointer-events-auto mt-6 inline-flex items-center gap-1.5 text-[12.5px] text-gray-500 underline-offset-4 hover:text-gray-200 hover:underline"
                >
                  <FileText className="h-3.5 w-3.5" /> Or start from the resume example
                </button>
              )}
            </div>
          )}

          {picker && (
            <BlockPicker
              mode={picker.mode}
              categories={pickerCategories}
              onPick={addBlock}
              onClose={() => setPicker(null)}
            />
          )}

          {dataDialog && <WorkspaceDataDialog onClose={() => setDataDialog(false)} onSecretsChanged={refreshSecrets} />}

          {inputDialog && triggerNode && (
            <RunInputDialog
              trigger={triggerNode.data}
              onCancel={() => setInputDialog(null)}
              onStart={async input => { const id = inputDialog; setInputDialog(null); await startRun(id, input) }}
            />
          )}

          {/* ─── Floating inspector / run sheet ─── */}
          {panelOpen && (
            <aside className="absolute bottom-3 right-3 top-16 z-20 flex w-80 flex-col overflow-hidden rounded-2xl border border-[var(--ws-line)]/[0.09] bg-[var(--ws-surface-0a0a0b)]/95 shadow-[0_30px_80px_-20px_rgba(0,0,0,0.9)] backdrop-blur-xl animate-in fade-in slide-in-from-right-4 duration-200">
              <div className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--ws-line)]/[0.06] px-3">
                <SegmentTabs
                  value={panelTab}
                  onChange={setPanelTab}
                  tabs={[
                    { id: 'inspector', label: 'Inspector' },
                    { id: 'run', label: `Run${history.length ? ` · ${history.length}` : ''}` },
                  ]}
                />
                <button onClick={() => setPanelOpen(false)} className={ui.iconBtn} aria-label="Close panel">
                  <X className="h-4 w-4" />
                </button>
              </div>

              {panelTab === 'inspector' && (
                selectedNode ? (
                  <StepInspector
                    workflow={wf}
                    dirty={dirty}
                    secretReferences={secretNames.map(n => `secrets.${n}`)}
                    node={selectedNode}
                    block={blockByType[selectedNode.data.blockType]}
                    issues={issuesByNode[selectedNode.id] ?? []}
                    references={referencesFor(selectedNode.id)}
                    readOnly={!canEdit}
                    lastRun={lastRunHere}
                    onChange={patch => updateStep(selectedNode.id, patch)}
                    onDelete={() => handleDeleteNode(selectedNode.id)}
                    onClose={() => setSelectedId(null)}
                    onRunFromHere={() => handleRun(selectedNode.id)}
                  />
                ) : (
                  <div className="min-h-0 flex-1 overflow-y-auto p-4">
                    {issues.length > 0 && (
                      <>
                        <MonoLabel index="!" className="mb-3">Problems</MonoLabel>
                        <ul className="mb-7 space-y-1.5">
                          {[...globalIssues, ...issues.filter(i => !globalIssues.includes(i))].map((i, k) => (
                            <li key={k}>
                              <button
                                onClick={() => i.node_id && nodes.some(n => n.id === i.node_id) && setSelectedId(i.node_id)}
                                className="w-full rounded-xl border border-red-400/15 bg-red-500/[0.04] px-3 py-2 text-left text-[12.5px] leading-snug text-red-200 hover:border-red-400/35"
                              >
                                {i.node_id && <span className="mr-1.5 font-mono text-[10.5px] text-red-300/70">{nodes.find(n => n.id === i.node_id)?.data.name ?? i.node_id}</span>}
                                {i.message}
                              </button>
                            </li>
                          ))}
                        </ul>
                      </>
                    )}
                    <div className="rounded-xl border border-dashed border-[var(--ws-line)]/[0.08] p-5 text-center">
                      <MousePointerClick className="mx-auto mb-3 h-5 w-5 text-[var(--ws-accent-soft)]" strokeWidth={1.5} />
                      <p className="text-[13.5px] text-[var(--ws-ink)]">Select a step</p>
                      <p className="mt-1 text-[12px] leading-relaxed text-gray-500">Click any step to set it up. Use {'{{…}}'} references to pass one step’s output into the next.</p>
                    </div>

                    <MonoLabel index="02" className="mb-3 mt-7">Workflow</MonoLabel>
                    <div className="space-y-1.5 text-[12.5px]">
                      <Row label="Status">{wf ? (wf.published_version ? `Published · v${wf.published_version}` : 'Draft') : 'Not saved yet'}</Row>
                      <Row label="Steps">{nodes.length}</Row>
                      <Row label="Connections">{edges.length}</Row>
                      {!canEdit && <Row label="Access">Read only</Row>}
                    </div>

                    <MonoLabel index="03" className="mb-3 mt-7">Shortcuts</MonoLabel>
                    <ul className="space-y-2 text-[12px] text-gray-500">
                      <li className="flex items-center justify-between">Save <Kbd>Ctrl S</Kbd></li>
                      <li className="flex items-center justify-between">Add a step <span className="font-mono text-[10.5px] text-gray-400">+ on a connection</span></li>
                      <li className="flex items-center justify-between">Delete selection <Kbd>⌫</Kbd></li>
                      <li className="flex items-center justify-between">Connect blocks <span className="font-mono text-[10.5px] text-gray-400">drag handle → handle</span></li>
                    </ul>
                  </div>
                )
              )}

              {panelTab === 'run' && (
                <div className="min-h-0 flex-1 overflow-y-auto p-4">
                  {!run ? (
                    <p className="rounded-xl border border-dashed border-[var(--ws-line)]/[0.08] px-4 py-5 text-center text-[12.5px] text-gray-600">
                      Press <span className="text-gray-300">Run once</span> to test the draft.
                    </p>
                  ) : (
                    <>
                      <div className="mb-4 flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <StatusDot tone={RUN_TONE[run.status]} />
                          <span className="text-[13.5px] capitalize text-[var(--ws-ink)]">{run.status}</span>
                          <span className="font-mono text-[10.5px] text-gray-600">{run.version ? `v${run.version}` : 'draft'}</span>
                        </div>
                        {runActive ? (
                          <button onClick={handleCancel} className={cn(ui.btnDanger, 'h-7 px-3 text-[12px]')}>Stop</button>
                        ) : (run.status === 'failed' || run.status === 'cancelled') && canEdit ? (
                          <button onClick={handleRetry} className={cn(ui.btnOutline, 'h-7 px-3 text-[12px]')}><RotateCcw className="h-3 w-3" /> Retry</button>
                        ) : null}
                      </div>
                      {run.error && <p className="mb-4 rounded-xl border border-red-400/20 bg-red-500/[0.06] px-3 py-2 text-[12.5px] leading-snug text-red-200">{run.error}</p>}

                      {run.result?.outputs?.length ? (
                        <div className="mb-6 space-y-3">
                          {run.result.outputs.map(o => (
                            <div key={o.node_id} className="rounded-xl border border-emerald-400/15 bg-emerald-500/[0.03] p-3">
                              <p className={cn(ui.mono, 'mb-2 text-emerald-300/80')}>{o.label || o.name}</p>
                              <OutputValue value={o.value} format={o.format} />
                              {isFileOutput(o.value) && <FileButton file={o.value} onError={m => flash({ tone: 'bad', text: m })} />}
                            </div>
                          ))}
                        </div>
                      ) : null}

                      <MonoLabel index="01" className="mb-3">Steps</MonoLabel>
                      <ol className="mb-6">
                        {runSteps.map((id, i) => {
                          const node = run.definition.nodes.find(n => n.id === id)!
                          const st = live[id]?.status ?? 'pending'
                          return (
                            <li key={id} className="relative flex items-start gap-3 pb-2.5 last:pb-0">
                              {i < runSteps.length - 1 && <span className={cn('absolute left-[11px] top-6 h-[calc(100%-14px)] w-px', st === 'succeeded' ? 'bg-emerald-400/40' : 'bg-[var(--ws-overlay)]/[0.07]')} />}
                              <span className={cn(
                                'relative z-10 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border font-mono text-[10px]',
                                st === 'running' && 'border-[var(--ws-accent)]/60 bg-[var(--ws-surface-1a120b)] text-[var(--ws-accent-soft)] shadow-[0_0_14px_rgba(var(--ws-accent-rgb),0.4)]',
                                st === 'succeeded' && 'border-emerald-400/30 bg-emerald-500/10 text-emerald-300',
                                st === 'failed' && 'border-red-400/40 bg-red-500/10 text-red-300',
                                (st === 'pending' || st === 'skipped' || st === 'cancelled') && 'border-[var(--ws-line)]/10 bg-[var(--ws-surface-0d0e10)] text-gray-600'
                              )}>
                                {st === 'running' ? <Loader2 className="h-3 w-3 animate-spin" /> : st === 'succeeded' ? <Check className="h-3 w-3" /> : st === 'failed' ? '!' : i + 1}
                              </span>
                              <button onClick={() => openStep(id)} className="min-w-0 flex-1 text-left">
                                <span className={cn('flex items-center justify-between gap-2 text-[13px] hover:text-[var(--ws-ink)]', st === 'pending' || st === 'skipped' ? 'text-gray-500' : 'text-gray-200')}>
                                  <span className="truncate">{node.name || id}</span>
                                  {live[id]?.duration_ms != null && <span className="shrink-0 font-mono text-[10px] text-gray-600">{fmtMs(live[id].duration_ms!)}</span>}
                                </span>
                                {live[id]?.note && <span className={cn('block truncate text-[11px]', st === 'failed' ? 'text-red-300/80' : 'text-gray-600')}>{live[id].note}</span>}
                              </button>
                            </li>
                          )
                        })}
                      </ol>

                      {stepDetail && (
                        <div className="mb-6 rounded-xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-surface-0c0d0f)] p-3">
                          <div className="mb-2 flex items-center justify-between">
                            <p className={ui.mono}>{run.definition.nodes.find(n => n.id === stepDetail.node_id)?.name || stepDetail.node_id}</p>
                            <button onClick={() => setStepDetail(null)} className="text-gray-600 hover:text-[var(--ws-ink)]" aria-label="Close step"><X className="h-3.5 w-3.5" /></button>
                          </div>
                          <p className="mb-2 text-[11px] text-gray-500">
                            {stepDetail.status} · attempt {stepDetail.attempt}{stepDetail.reused ? ' · reused' : ''}
                            {typeof stepDetail.meta?.model === 'string' ? ` · ${stepDetail.meta.model}` : ''}
                            {typeof stepDetail.meta?.input_tokens === 'number' ? ` · ${stepDetail.meta.input_tokens}+${stepDetail.meta.output_tokens} tokens` : ''}
                          </p>
                          {stepDetail.error && <p className="mb-2 text-[12px] text-red-300">{stepDetail.error}</p>}
                          <p className={cn(ui.mono, 'mb-1 flex items-center justify-between')}>
                            Output
                            {stepDetail.output_truncated && (
                              <button
                                onClick={() => downloadFromApi(`/api/py/workflow-runs/${run.id}/steps/${encodeURIComponent(stepDetail.node_id)}/output`, `${stepDetail.node_id}-output.json`).catch(e => flash({ tone: 'bad', text: e.message }))}
                                className="flex items-center gap-1 normal-case tracking-normal text-[var(--ws-accent-soft)] hover:text-[var(--ws-ink)]"
                              >
                                <Download className="h-3 w-3" /> Full output ({Math.round((stepDetail.output_size ?? 0) / 1024)} KB)
                              </button>
                            )}
                          </p>
                          <Pre value={stepDetail.output_truncated ? (stepDetail.output as { $preview?: string })?.$preview + '…' : stepDetail.output} />
                          {isFileOutput(stepDetail.output) && <FileButton file={stepDetail.output} onError={m => flash({ tone: 'bad', text: m })} />}
                          <p className={cn(ui.mono, 'mb-1 mt-3')}>Input</p>
                          <Pre value={stepDetail.input} />
                        </div>
                      )}

                      <MonoLabel index="02" className="mb-3">Log</MonoLabel>
                      <ol className="mb-6 space-y-0.5 rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-surface-0c0d0f)] p-2 font-mono text-[11px]">
                        {runLog.length === 0 && <li className="px-1.5 py-1 text-gray-700">Waiting…</li>}
                        {runLog.map(ev => (
                          <li key={ev.seq} className="flex gap-2 rounded-md px-1.5 py-1">
                            <span className="text-gray-700">{new Date(ev.at).toLocaleTimeString([], { hour12: false })}</span>
                            <span className="truncate text-gray-400">
                              {ev.type}{ev.node_id ? ` · ${ev.node_id}` : ''}{ev.error ? ` · ${ev.error}` : ''}
                            </span>
                          </li>
                        ))}
                      </ol>
                    </>
                  )}

                  {history.length > 0 && (
                    <>
                      <MonoLabel index="03" className="mb-3">Recent runs</MonoLabel>
                      <ul className="space-y-1">
                        {history.map(h => (
                          <li key={h.id}>
                            <button
                              onClick={() => attachRun(h.id)}
                              className={cn('flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-[12px] transition-colors hover:bg-[var(--ws-overlay)]/[0.04]', run?.id === h.id && 'bg-[var(--ws-overlay)]/[0.05]')}
                            >
                              <StatusDot tone={RUN_TONE[h.status]} />
                              <span className="flex-1 text-gray-300">{new Date(h.created_at).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</span>
                              <span className="font-mono text-[10px] text-gray-600">{SOURCE_LABEL[h.source] ?? h.source} · {h.version ? `v${h.version}` : 'draft'}</span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </div>
              )}
            </aside>
          )}
        </section>
      </div>
    </div>
  )
}

// ─── Inspector for one step ───

function StepInspector({
  workflow, dirty, secretReferences, node, block, issues, references, readOnly, lastRun, onChange, onDelete, onClose, onRunFromHere,
}: {
  workflow: Workflow | null
  dirty: boolean
  secretReferences: string[]
  node: Node<StepData>
  block: BlockDef | undefined
  issues: Issue[]
  references: string[]
  readOnly: boolean
  lastRun: Run | null
  onChange: (patch: Partial<StepData>) => void
  onDelete: () => void
  onClose: () => void
  onRunFromHere: () => void
}) {
  const fieldIssues: Record<string, string[]> = {}
  const otherIssues: string[] = []
  for (const i of issues) {
    const top = i.field?.split('.')[0]
    if (top && block?.config_schema.properties?.[top]) (fieldIssues[top] ||= []).push(i.message.replace(new RegExp(`^${i.field}: `), ''))
    else otherIssues.push(i.message)
  }
  const visual = visualFor(block, node.data.config)
  const isTrigger = block?.kind === 'trigger'
  const canRunFrom = !readOnly && lastRun && !isTrigger && lastRun.definition.nodes.some(n => n.id === node.id)

  return (
    <>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        <div className="flex items-center justify-between">
          <MonoLabel index="◆">{visual.category}{block ? ` · ${block.name}` : ''}</MonoLabel>
          <button onClick={onClose} className={ui.iconBtn} aria-label="Deselect step">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div>
          <label className={cn(ui.mono, 'mb-1.5 block')}>Name</label>
          <input type="text" value={node.data.name} disabled={readOnly} onChange={e => onChange({ name: e.target.value })} className="ws-field h-9 w-full px-3 text-[13px]" />
          <p className="mt-1 font-mono text-[10.5px] text-gray-600">id: {node.id}{isTrigger ? ' · referenced as trigger' : ` · {{steps.${node.id}.output…}}`}</p>
        </div>

        {otherIssues.map((m, k) => (
          <p key={k} className="rounded-xl border border-red-400/20 bg-red-500/[0.05] px-3 py-2 text-[12px] leading-snug text-red-200">{m}</p>
        ))}

        {!block ? (
          <p className="text-[12.5px] text-gray-500">This block type ({node.data.blockType}) no longer exists. Delete the step.</p>
        ) : !block.available ? (
          <p className="rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] px-3 py-2 text-[12.5px] leading-snug text-gray-400">
            {block.unavailable_reason ?? 'Not available'}. You can keep it on the canvas, but the workflow can’t run or be published until it’s removed or the server is set up.
          </p>
        ) : (
          <ConfigForm
            schema={block.config_schema}
            value={node.data.config}
            onChange={config => onChange({ config })}
            issues={fieldIssues}
            presets={block.presets}
            references={references}
            secretReferences={secretReferences}
            readOnly={readOnly}
          />
        )}

        {isTrigger && (
          <TriggerPanel
            blockType={node.data.blockType}
            workflowId={workflow?.id ?? null}
            publishedVersion={workflow?.published_version ?? null}
            dirty={dirty}
            canEdit={!readOnly}
            config={node.data.config}
          />
        )}

        {block?.available && !isTrigger && (
          <details className="rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] px-3 py-2">
            <summary className="cursor-pointer text-[12.5px] text-gray-400">Retries, timeout and errors</summary>
            <div className="mt-3 space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <label className="text-[11px] text-gray-500">
                  Attempts
                  <input type="number" min={1} max={5} disabled={readOnly}
                    value={node.data.retry?.max_attempts ?? block.default_attempts}
                    onChange={e => onChange({ retry: { max_attempts: Math.min(5, Math.max(1, parseInt(e.target.value) || 1)), backoff_s: node.data.retry?.backoff_s ?? 2 } })}
                    className="ws-field mt-1 h-8 w-full px-2 font-mono text-[12px]" />
                </label>
                <label className="text-[11px] text-gray-500">
                  Timeout (s)
                  <input type="number" min={1} max={900} disabled={readOnly}
                    value={node.data.timeout_s ?? block.default_timeout_s}
                    onChange={e => onChange({ timeout_s: Math.min(900, Math.max(1, parseInt(e.target.value) || block.default_timeout_s)) })}
                    className="ws-field mt-1 h-8 w-full px-2 font-mono text-[12px]" />
                </label>
              </div>
              <label className="flex items-center justify-between text-[12px] text-gray-400">
                Keep going if this step fails
                <input type="checkbox" disabled={readOnly} checked={node.data.on_error === 'continue'}
                  onChange={e => onChange({ on_error: e.target.checked ? 'continue' : 'fail' })} className="accent-[var(--ws-accent)]" />
              </label>
              {block.side_effects && (
                <p className="text-[11px] leading-snug text-amber-300/80">
                  This step reaches outside the app. If the server restarts mid-step it may run twice; it sends an Idempotency-Key header so the receiver can ignore the repeat.
                </p>
              )}
            </div>
          </details>
        )}
      </div>

      <div className="space-y-2 border-t border-[var(--ws-line)]/[0.06] p-3">
        {canRunFrom && (
          <button onClick={onRunFromHere} className={cn(ui.btnOutline, 'h-9 w-full')} title="Reuse earlier steps' results from the last run">
            <CornerDownRight className="h-3.5 w-3.5" />
            Run from this step
          </button>
        )}
        {!readOnly && (
          <button onClick={onDelete} className={cn(ui.btnDanger, 'h-9 w-full')}>
            <Trash2 className="h-3.5 w-3.5" />
            Delete step
          </button>
        )}
      </div>
    </>
  )
}

// ─── Asking for the trigger's input ───

function RunInputDialog({ trigger, onCancel, onStart }: {
  trigger: StepData
  onCancel: () => void
  onStart: (input: Record<string, unknown>) => Promise<void>
}) {
  const isFile = trigger.blockType === 'trigger.file_upload'
  const isHook = trigger.blockType === 'trigger.webhook'
  const [body, setBody] = useState('{\n  "hello": "world"\n}')
  const fields = ((trigger.config.fields as { name: string; label?: string; type: string; required?: boolean }[] | undefined) ?? [])
  const accept = ((trigger.config.accept as string[] | undefined) ?? ['pdf', 'docx', 'txt']).map(x => `.${x}`).join(',')
  const [values, setValues] = useState<Record<string, unknown>>({})
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [working, setWorking] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setWorking(true)
    try {
      if (isFile) {
        if (!file) throw new Error('Choose a file')
        const up = await workflowsApi.uploadFile(file)
        await onStart({ file_id: up.file_id })
      } else if (isHook) {
        let parsed: unknown = body
        try {
          parsed = body.trim() ? JSON.parse(body) : null
        } catch {
          // not JSON: send it as text, as a webhook with a text body would
        }
        await onStart({ body: parsed, query: {}, headers: { 'content-type': 'application/json' } })
      } else {
        await onStart(values)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong')
      setWorking(false)
    }
  }

  return (
    <div className="absolute inset-0 z-40 flex items-start justify-center bg-black/55 p-6 pt-24 backdrop-blur-[2px]" onMouseDown={onCancel}>
      <form onSubmit={submit} onMouseDown={e => e.stopPropagation()} className="w-full max-w-md rounded-2xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)] p-5 shadow-[0_40px_120px_-30px_rgba(0,0,0,0.95)] animate-in fade-in zoom-in-95">
        <h2 className="text-[16px] tracking-tight text-[var(--ws-ink)]">Run once</h2>
        <p className="mb-4 mt-0.5 text-[12.5px] text-gray-500">
          {isFile ? 'Choose the document to start with.' : isHook ? 'A sample body, as if a service had called the webhook.' : 'Fill in the workflow’s input.'}
        </p>
        {isHook ? (
          <textarea rows={8} value={body} onChange={e => setBody(e.target.value)} spellCheck={false}
            className="ws-field w-full resize-y px-3 py-2 font-mono text-[12px] leading-relaxed" />
        ) : isFile ? (
          <label className="flex cursor-pointer flex-col items-center gap-2 rounded-xl border-2 border-dashed border-[var(--ws-line)]/10 px-4 py-8 text-center hover:border-[var(--ws-accent)]/50">
            <FileText className="h-5 w-5 text-[var(--ws-accent-soft)]" />
            <span className="text-[13px] text-gray-200">{file ? file.name : 'Choose a file'}</span>
            <span className="text-[11px] text-gray-600">{accept.replaceAll(',', ' ')} · up to 20 MB</span>
            <input type="file" accept={accept} className="hidden" onChange={e => setFile(e.target.files?.[0] ?? null)} />
          </label>
        ) : (
          <div className="space-y-3">
            {fields.map(f => (
              <label key={f.name} className="block">
                <span className={cn(ui.mono, 'mb-1.5 block')}>{f.label || f.name}{f.required === false ? '' : ' *'}</span>
                {f.type === 'textarea' ? (
                  <textarea rows={5} value={String(values[f.name] ?? '')} onChange={e => setValues(v => ({ ...v, [f.name]: e.target.value }))} className="ws-field w-full resize-y px-3 py-2 text-[13px]" />
                ) : f.type === 'boolean' ? (
                  <input type="checkbox" checked={!!values[f.name]} onChange={e => setValues(v => ({ ...v, [f.name]: e.target.checked }))} className="accent-[var(--ws-accent)]" />
                ) : (
                  <input
                    type={f.type === 'number' ? 'number' : 'text'}
                    value={String(values[f.name] ?? '')}
                    onChange={e => setValues(v => ({ ...v, [f.name]: f.type === 'number' ? (e.target.value === '' ? undefined : Number(e.target.value)) : e.target.value }))}
                    className="ws-field h-9 w-full px-3 text-[13px]"
                  />
                )}
              </label>
            ))}
          </div>
        )}
        {error && <p className="mt-3 text-[12px] text-red-300">{error}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onCancel} className={ui.btnOutline}>Cancel</button>
          <button type="submit" disabled={working} className={ui.btnPrimary}>
            {working ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5 fill-current" />}
            Run
          </button>
        </div>
      </form>
    </div>
  )
}

// ─── Small pieces ───

type FileOutput = { file_id: string; name: string; size?: number }

function isFileOutput(v: unknown): v is FileOutput {
  return !!v && typeof v === 'object' && typeof (v as FileOutput).file_id === 'string' && typeof (v as FileOutput).name === 'string'
}

function FileButton({ file, onError }: { file: FileOutput; onError: (message: string) => void }) {
  return (
    <button
      onClick={() => downloadFromApi(`/api/py/workflow-files/${file.file_id}`, file.name).catch(e => onError(e.message))}
      className={cn(ui.btnOutline, 'mt-2 h-8 px-3 text-[12px]')}
    >
      <Download className="h-3.5 w-3.5" /> {file.name}{file.size ? ` · ${Math.max(1, Math.round(file.size / 1024))} KB` : ''}
    </button>
  )
}

function OutputValue({ value, format }: { value: unknown; format: string }) {
  if (format === 'markdown' && typeof value === 'string') return <Markdown content={value} className="text-[13px]" />
  if (typeof value === 'string' && format !== 'json') return <p className="whitespace-pre-wrap text-[13px] leading-relaxed text-gray-200">{value}</p>
  return <Pre value={value} />
}

function Pre({ value }: { value: unknown }) {
  const text = value === undefined || value === null ? '—' : typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  return <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-[var(--ws-surface-070708)]/30 p-2 font-mono text-[11px] leading-relaxed text-gray-300">{text}</pre>
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.02] px-3 py-2">
      <span className="text-gray-500">{label}</span>
      <span className="text-gray-200">{children}</span>
    </div>
  )
}

function fmtMs(ms: number) {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

function CanvasButton({ icon: Icon, label, onClick, active }: { icon: LucideIcon; label: string; onClick: () => void; active?: boolean }) {
  return (
    <button
      onClick={onClick}
      title={label}
      aria-label={label}
      className={cn('flex h-7 w-7 items-center justify-center rounded-full transition-colors hover:bg-[var(--ws-overlay)]/[0.08] hover:text-[var(--ws-ink)]', active ? 'bg-[var(--ws-overlay)]/[0.08] text-[var(--ws-accent-soft)]' : 'text-gray-400')}
    >
      <Icon className="h-3.5 w-3.5" />
    </button>
  )
}
