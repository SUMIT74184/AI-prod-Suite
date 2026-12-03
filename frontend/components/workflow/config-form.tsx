'use client'

import { useEffect, useState } from 'react'
import { Plus, Trash2, Braces } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ui } from '@/components/workspace/kit'
import type { BlockPreset, JsonSchema } from '@/lib/workflows/types'
import LibraryPromptForm from '@/components/workflow/library-prompt-form'

/**
 * The inspector form for one step, built from the block's JSON Schema (pydantic output).
 * Fields marked `template` accept {{references}}; `references` lists the ones in reach.
 */
export default function ConfigForm({
  schema, value, onChange, issues, presets, references, secretReferences = [], readOnly,
}: {
  schema: JsonSchema
  value: Record<string, unknown>
  onChange: (next: Record<string, unknown>) => void
  issues: Record<string, string[]>
  presets: BlockPreset[]
  references: string[]
  /** {{secrets.X}} references, offered only in fields that allow secrets */
  secretReferences?: string[]
  readOnly?: boolean
}) {
  const props = schema.properties ?? {}
  if (schema.ui === 'library_prompt') {
    return <LibraryPromptForm value={value} onChange={onChange} issues={issues} references={references} readOnly={readOnly} />
  }
  return (
    <div className="space-y-4">
      {Object.entries(props).map(([key, raw]) => {
        const field = resolve(raw, schema)
        return (
          <FieldRow key={key} label={field.title || humanize(key)} hint={field.description} issues={issues[key]}>
            <Field
              name={key}
              schema={field}
              root={schema}
              value={value[key] !== undefined ? value[key] : field.default}
              onChange={v => onChange({ ...value, [key]: v })}
              presets={presets}
              references={field.secrets ? [...references, ...secretReferences] : references}
              readOnly={readOnly}
            />
          </FieldRow>
        )
      })}
    </div>
  )
}

function FieldRow({ label, hint, issues, children }: { label: string; hint?: string; issues?: string[]; children: React.ReactNode }) {
  return (
    <div>
      <label className={cn(ui.mono, 'mb-1.5 block')}>{label}</label>
      {children}
      {hint && <p className="mt-1 text-[11px] leading-snug text-gray-600">{hint}</p>}
      {issues?.map((m, i) => <p key={i} className="mt-1 text-[11.5px] leading-snug text-red-300">{m}</p>)}
    </div>
  )
}

const NULL_LABEL: Record<string, string> = { preset: 'None: my instructions only', output_format: "The task's default" }

function Field({
  name, schema, root, value, onChange, presets, references, readOnly,
}: {
  name: string
  schema: JsonSchema
  root: JsonSchema
  value: unknown
  onChange: (v: unknown) => void
  presets: BlockPreset[]
  references: string[]
  readOnly?: boolean
}) {
  const nullable = !!schema.anyOf?.some(s => s.type === 'null')
  const s = nullable ? resolve(schema.anyOf!.find(x => x.type !== 'null')!, root) : schema

  if (s.enum) {
    const label = (v: unknown) => (name === 'preset' ? presets.find(p => p.key === v)?.name : undefined) ?? String(v).replace(/_/g, ' ')
    return (
      <select
        disabled={readOnly}
        value={value === null || value === undefined ? '' : String(value)}
        onChange={e => onChange(e.target.value === '' ? null : e.target.value)}
        className="ws-field h-9 w-full px-2.5 text-[13px]"
      >
        {nullable && <option value="">{NULL_LABEL[name] ?? 'Default'}</option>}
        {s.enum.map(v => <option key={String(v)} value={String(v)}>{label(v)}</option>)}
      </select>
    )
  }

  if (s.type === 'boolean') {
    return (
      <button
        type="button"
        disabled={readOnly}
        onClick={() => onChange(!value)}
        className={cn('relative h-5 w-9 rounded-full transition-colors', value ? 'bg-[var(--ws-accent)]' : 'bg-[var(--ws-overlay)]/10')}
        aria-pressed={!!value}
      >
        <span className={cn('absolute top-0.5 h-4 w-4 rounded-full bg-[var(--ws-button)] transition-all', value ? 'left-[18px]' : 'left-0.5')} />
      </button>
    )
  }

  if (s.type === 'integer' || s.type === 'number') {
    return (
      <input
        type="number"
        disabled={readOnly}
        min={s.minimum}
        max={s.maximum}
        value={value === null || value === undefined ? '' : String(value)}
        onChange={e => onChange(e.target.value === '' ? null : s.type === 'integer' ? parseInt(e.target.value) : Number(e.target.value))}
        className="ws-field h-9 w-full px-3 font-mono text-[12.5px]"
      />
    )
  }

  if (s.type === 'string') {
    const text = typeof value === 'string' ? value : value == null ? '' : String(value)
    return (
      <TemplateText
        value={text}
        onChange={onChange}
        multiline={s.ui === 'textarea'}
        template={!!s.template}
        references={references}
        readOnly={readOnly}
      />
    )
  }

  if (s.type === 'array' && s.items) {
    const item = resolve(s.items, root)
    const list = Array.isArray(value) ? value : []
    if (item.enum) {
      return (
        <div className="flex flex-wrap gap-1.5">
          {item.enum.map(opt => {
            const on = list.includes(opt)
            return (
              <button
                key={String(opt)}
                type="button"
                disabled={readOnly}
                onClick={() => onChange(on ? list.filter(x => x !== opt) : [...list, opt])}
                className={cn('rounded-full border px-2.5 py-1 font-mono text-[11px] transition-colors',
                  on ? 'border-[var(--ws-accent)]/50 bg-[var(--ws-accent)]/10 text-[var(--ws-accent-soft)]' : 'border-[var(--ws-line)]/10 text-gray-500 hover:text-gray-300')}
              >
                {String(opt)}
              </button>
            )
          })}
        </div>
      )
    }
    if (item.properties) {
      const blank = Object.fromEntries(Object.entries(item.properties).map(([k, p]) => [k, resolve(p, root).default ?? (k === 'name' ? `field${list.length + 1}` : '')]))
      return (
        <div className="space-y-2">
          {list.map((entry, i) => (
            <div key={i} className="relative rounded-xl border border-[var(--ws-line)]/[0.07] bg-[var(--ws-overlay)]/[0.02] p-3 pr-9">
              {!readOnly && (
                <button type="button" onClick={() => onChange(list.filter((_, j) => j !== i))} className="absolute right-2 top-2 text-gray-600 hover:text-red-300" aria-label="Remove">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
              <ConfigForm
                schema={{ ...item, $defs: root.$defs }}
                value={(entry ?? {}) as Record<string, unknown>}
                onChange={v => onChange(list.map((x, j) => (j === i ? v : x)))}
                issues={{}}
                presets={presets}
                references={[]}
                readOnly={readOnly}
              />
            </div>
          ))}
          {!readOnly && (s.maxItems === undefined || list.length < s.maxItems) && (
            <button type="button" onClick={() => onChange([...list, blank])} className={cn(ui.btnOutline, 'h-8 w-full')}>
              <Plus className="h-3.5 w-3.5" /> Add
            </button>
          )}
        </div>
      )
    }
  }

  if (s.ui === 'json') {
    return <JsonText value={value} onChange={onChange} template={!!s.template} references={references} readOnly={readOnly} />
  }

  if (s.type === 'object' && s.additionalProperties && !s.properties) {
    const ap = s.additionalProperties
    const textOnly = typeof ap === 'object' && ap.type === 'string'
    if (textOnly || ap === true || (typeof ap === 'object' && !ap.type)) {
      return (
        <KeyValue
          value={(value ?? {}) as Record<string, unknown>}
          onChange={onChange}
          readOnly={readOnly}
          keyLabel={name === 'headers' ? 'Header' : 'Name'}
          references={s.template ? references : []}
        />
      )
    }
  }

  return <JsonText value={value} onChange={onChange} template={!!s.template} references={references} readOnly={readOnly} />
}

export function TemplateText({ value, onChange, multiline, template, references, readOnly }: {
  value: string; onChange: (v: string) => void; multiline: boolean; template: boolean; references: string[]; readOnly?: boolean
}) {
  const cls = cn('ws-field w-full px-3 text-[13px]', template && 'font-mono text-[12px]')
  return (
    <div>
      {multiline ? (
        <textarea disabled={readOnly} value={value} onChange={e => onChange(e.target.value)} rows={4} className={cn(cls, 'resize-y py-2 leading-relaxed')} />
      ) : (
        <input disabled={readOnly} value={value} onChange={e => onChange(e.target.value)} className={cn(cls, 'h-9')} />
      )}
      {template && !readOnly && references.length > 0 && (
        <ReferencePicker onPick={ref => onChange(`${value}${value && !value.endsWith(' ') ? ' ' : ''}{{${ref}}}`)} references={references} />
      )}
    </div>
  )
}

function ReferencePicker({ references, onPick }: { references: string[]; onPick: (ref: string) => void }) {
  return (
    <label className="mt-1.5 flex items-center gap-1.5 text-[11px] text-gray-500">
      <Braces className="h-3 w-3" />
      <select
        value=""
        onChange={e => e.target.value && onPick(e.target.value)}
        className="min-w-0 flex-1 cursor-pointer bg-transparent text-[11px] text-gray-400 outline-none hover:text-gray-200"
      >
        <option value="">Insert a reference…</option>
        {references.map(r => <option key={r} value={r}>{`{{${r}}}`}</option>)}
      </select>
    </label>
  )
}

function KeyValue({ value, onChange, readOnly, keyLabel, references }: {
  value: Record<string, unknown>; onChange: (v: Record<string, unknown>) => void; readOnly?: boolean; keyLabel: string; references: string[]
}) {
  const rows = Object.entries(value).map(([k, v]) => [k, typeof v === 'string' ? v : JSON.stringify(v)] as [string, string])
  const set = (next: [string, string][]) => onChange(Object.fromEntries(next))
  return (
    <div className="space-y-1.5">
      {rows.map(([k, v], i) => (
        <div key={i} className="flex gap-1.5">
          <input disabled={readOnly} value={k} placeholder={keyLabel} onChange={e => set(rows.map((r, j) => (j === i ? [e.target.value, r[1]] : r)))} className="ws-field h-8 w-2/5 px-2 font-mono text-[11.5px]" />
          <input disabled={readOnly} value={v} placeholder="Value" onChange={e => set(rows.map((r, j) => (j === i ? [r[0], e.target.value] : r)))} className="ws-field h-8 min-w-0 flex-1 px-2 font-mono text-[11.5px]" />
          {!readOnly && (
            <button type="button" onClick={() => set(rows.filter((_, j) => j !== i))} className="text-gray-600 hover:text-red-300" aria-label="Remove">
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      ))}
      {!readOnly && (
        <div className="flex items-center gap-3">
          <button type="button" onClick={() => set([...rows, ['', '']])} className="inline-flex items-center gap-1 text-[11.5px] text-gray-500 hover:text-gray-200">
            <Plus className="h-3 w-3" /> Add {keyLabel.toLowerCase()}
          </button>
          {references.length > 0 && rows.length > 0 && (
            <div className="min-w-0 flex-1">
              <ReferencePicker
                references={references}
                onPick={ref => set(rows.map((r, j) => (j === rows.length - 1 ? [r[0], `${r[1]}{{${ref}}}`] : r)))}
              />
            </div>
          )}
        </div>
      )}
    </div>
  )
}

/** JSON when it parses, plain text otherwise (a body can be either). */
function JsonText({ value, onChange, template, references, readOnly }: {
  value: unknown; onChange: (v: unknown) => void; template: boolean; references: string[]; readOnly?: boolean
}) {
  const show = (v: unknown) => (v === undefined || v === null ? '' : typeof v === 'string' ? v : JSON.stringify(v, null, 2))
  const [text, setText] = useState(show(value))
  useEffect(() => setText(show(value)), [value])
  const commit = (t: string) => {
    if (!t.trim()) return onChange(null)
    try {
      onChange(JSON.parse(t))
    } catch {
      onChange(t)
    }
  }
  return (
    <div>
      <textarea
        disabled={readOnly}
        value={text}
        onChange={e => setText(e.target.value)}
        onBlur={e => commit(e.target.value)}
        rows={4}
        spellCheck={false}
        className="ws-field w-full resize-y px-3 py-2 font-mono text-[12px] leading-relaxed"
      />
      {template && !readOnly && references.length > 0 && (
        <ReferencePicker references={references} onPick={ref => { const t = `${text}{{${ref}}}`; setText(t); commit(t) }} />
      )}
    </div>
  )
}

function resolve(s: JsonSchema, root: JsonSchema): JsonSchema {
  if (s.$ref) {
    const name = s.$ref.split('/').pop()!
    return { ...(root.$defs?.[name] ?? {}), ...s, $ref: undefined }
  }
  return s
}

function humanize(key: string) {
  return key.replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase())
}
