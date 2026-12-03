// Shapes returned by backend/app/routers/workflows.py (see workflow_engine_plan.md)

export type BlockKind = 'trigger' | 'ai' | 'action' | 'data' | 'logic' | 'output'

/** A JSON Schema as pydantic writes it, plus our UI hints ("ui", "template"). */
export interface JsonSchema {
  type?: string
  title?: string
  description?: string
  default?: unknown
  enum?: unknown[]
  anyOf?: JsonSchema[]
  items?: JsonSchema
  properties?: Record<string, JsonSchema>
  required?: string[]
  additionalProperties?: boolean | JsonSchema
  $ref?: string
  $defs?: Record<string, JsonSchema>
  minimum?: number
  maximum?: number
  maxLength?: number
  maxItems?: number
  pattern?: string
  ui?: 'textarea' | 'json' | 'library_prompt'
  template?: boolean
  /** The field may use {{secrets.NAME}} */
  secrets?: boolean
}

export interface BlockPreset {
  key: string
  name: string
  description: string
  icon: string
  output_format: 'text' | 'json'
  shape?: unknown
}

export interface BlockDef {
  type: string
  kind: BlockKind
  name: string
  description: string
  icon: string
  available: boolean
  unavailable_reason: string | null
  side_effects: boolean
  default_attempts: number
  default_timeout_s: number
  config_schema: JsonSchema
  default_config: Record<string, unknown>
  output_schema: JsonSchema
  presets: BlockPreset[]
}

export interface DefinitionNode {
  id: string
  type: string
  name: string
  config: Record<string, unknown>
  position: { x: number; y: number }
  retry?: { max_attempts: number; backoff_s: number }
  timeout_s?: number
  on_error?: 'fail' | 'continue'
}

export interface Definition {
  schema_version: 1
  nodes: DefinitionNode[]
  edges: { id?: string; source: string; target: string; source_handle?: 'true' | 'false' }[]
}

export interface Issue {
  node_id: string | null
  field: string | null
  message: string
}

export type RunSource = 'editor' | 'api' | 'retry' | 'webhook' | 'schedule'

export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type StepStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'cancelled'

export interface WorkflowSummary {
  id: string
  name: string
  description: string
  status: 'draft' | 'active' | 'archived'
  published_version: number | null
  created_at: string
  updated_at: string
  can_edit: boolean
  node_count?: number
  last_run_status?: RunStatus | null
  last_run_at?: string | null
}

export interface Workflow extends WorkflowSummary {
  definition: Definition
}

export interface StepRun {
  node_id: string
  block_type: string
  status: StepStatus
  attempt: number
  error: string | null
  meta: Record<string, unknown>
  reused: boolean
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  input?: unknown
  output?: unknown
  output_truncated?: boolean
  output_size?: number | null
}

export interface RunOutput {
  node_id: string
  name: string
  label: string | null
  value: unknown
  format: 'markdown' | 'text' | 'json'
}

export interface Run {
  id: string
  workflow_id: string
  status: RunStatus
  version: number | null
  trigger_type: string
  source: RunSource
  input: Record<string, unknown>
  result: { outputs: RunOutput[] } | null
  error: string | null
  error_node_id: string | null
  from_node: string | null
  reused_from_run_id: string | null
  cancel_requested: boolean
  definition: Definition
  created_at: string
  started_at: string | null
  finished_at: string | null
  last_event_id: number
  steps: StepRun[]
}

export interface RunSummary {
  id: string
  status: RunStatus
  version: number | null
  trigger_type: string
  source: RunSource
  error: string | null
  error_node_id: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

/** A run from the workspace-wide list (GET /api/py/workflow-runs). */
export interface WorkspaceRun extends RunSummary {
  workflow_id: string
  workflow_name: string
}

export interface RunEvent {
  seq: number
  type: string
  node_id: string | null
  at: string
  attempt?: number
  duration_ms?: number
  preview?: string
  error?: string
  will_retry?: boolean
  [key: string]: unknown
}

export const FINAL_EVENTS = ['run.succeeded', 'run.failed', 'run.cancelled']

export interface SecretInfo {
  name: string
  created_by: string | null
  updated_at: string
  used_by: string[]
}

export interface HookInfo {
  enabled: boolean
  token_hint?: string
  created_at?: string
  last_called_at?: string | null
  /** Only in the answer that created the URL */
  url?: string
}

export interface ScheduleInfo {
  cron: string
  timezone: string
  enabled: boolean
  next_run_at: string | null
  last_run_at: string | null
  last_error: string | null
  upcoming: string[]
}

export interface TableInfo {
  name: string
  rows: number
  updated_at: string
}

export interface TableRow {
  id: string
  key: string | null
  data: Record<string, unknown>
  created_at: string
  updated_at: string
}
