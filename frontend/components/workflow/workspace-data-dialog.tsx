'use client'

import { confirmAction } from '@/components/feedback/dialogs'

import { useEffect, useState } from 'react'
import { KeyRound, Table2, Trash2, X, Loader2, Plus, ChevronLeft } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ui } from '@/components/workspace/kit'
import { SegmentTabs } from '@/components/workspace/review-report'
import { workflowsApi, WorkflowApiError } from '@/lib/workflows/api'
import type { SecretInfo, TableInfo, TableRow } from '@/lib/workflows/types'

const NAME = /^[A-Z][A-Z0-9_]{0,63}$/

/** The workspace's secrets (names only; values are write-only) and its tables. */
export default function WorkspaceDataDialog({ onClose, onSecretsChanged }: { onClose: () => void; onSecretsChanged: () => void }) {
  const [tab, setTab] = useState<'secrets' | 'tables'>('secrets')
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="absolute inset-0 z-40 flex items-start justify-center bg-black/55 p-6 pt-16 backdrop-blur-[2px]" onMouseDown={onClose}>
      <div onMouseDown={e => e.stopPropagation()} role="dialog" aria-label="Secrets and tables"
        className="flex max-h-[min(600px,100%)] w-full max-w-[640px] flex-col overflow-hidden rounded-2xl border border-[var(--ws-line)]/10 bg-[var(--ws-surface-111113)] shadow-[0_40px_120px_-30px_rgba(0,0,0,0.95)] animate-in fade-in zoom-in-95">
        <div className="flex items-center justify-between border-b border-[var(--ws-line)]/[0.07] p-4">
          <SegmentTabs value={tab} onChange={setTab} tabs={[{ id: 'secrets', label: 'Secrets' }, { id: 'tables', label: 'Tables' }]} />
          <button onClick={onClose} className={ui.iconBtn} aria-label="Close"><X className="h-4 w-4" /></button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {tab === 'secrets' ? <Secrets onChanged={onSecretsChanged} /> : <Tables />}
        </div>
      </div>
    </div>
  )
}

function Secrets({ onChanged }: { onChanged: () => void }) {
  const [data, setData] = useState<{ configured: boolean; can_edit: boolean; items: SecretInfo[] } | null>(null)
  const [name, setName] = useState('')
  const [value, setValue] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = () => workflowsApi.secrets().then(setData).catch(e => setError(e.message))
  useEffect(() => { load() }, [])

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    const n = (editing ?? name).trim()
    if (!NAME.test(n)) return setError('Use capital letters, digits and _, starting with a letter, e.g. API_TOKEN.')
    setBusy(true)
    setError(null)
    try {
      await workflowsApi.putSecret(n, value)
      setName('')
      setValue('')
      setEditing(null)
      await load()
      onChanged()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (s: SecretInfo) => {
    if (!(await confirmAction(s.used_by.length ? `${s.name} is used by ${s.used_by.join(', ')}. Delete it anyway? Those workflows will stop working.` : `Delete ${s.name}?`))) return
    try {
      await workflowsApi.deleteSecret(s.name, s.used_by.length > 0)
      await load()
      onChanged()
    } catch (err) {
      setError(err instanceof WorkflowApiError || err instanceof Error ? err.message : 'Could not delete')
    }
  }

  if (!data) return error ? <p className="text-[12.5px] text-red-300">{error}</p> : <Loader2 className="h-4 w-4 animate-spin text-gray-500" />
  return (
    <div className="space-y-4">
      <p className="text-[12.5px] leading-relaxed text-gray-500">
        Use a secret in an HTTP step’s URL, headers or body as <span className="font-mono text-gray-300">{'{{secrets.NAME}}'}</span>.
        Values are encrypted, can’t be read back, and are hidden in run logs.
      </p>
      {!data.configured && (
        <p className="rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-3 py-2 text-[12px] text-amber-200">
          The server has no SECRETS_ENCRYPTION_KEY, so secrets can’t be saved yet.
        </p>
      )}
      <ul className="space-y-1.5">
        {data.items.length === 0 && <li className="text-[12.5px] text-gray-600">No secrets yet.</li>}
        {data.items.map(s => (
          <li key={s.name} className="flex items-center gap-3 rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.02] px-3 py-2">
            <KeyRound className="h-3.5 w-3.5 text-[var(--ws-accent-soft)]" />
            <div className="min-w-0 flex-1">
              <p className="font-mono text-[12.5px] text-[var(--ws-ink)]">{s.name}</p>
              <p className="truncate text-[11px] text-gray-500">
                {s.used_by.length ? `Used by ${s.used_by.join(', ')}` : 'Not used'} · updated {new Date(s.updated_at).toLocaleDateString()}
              </p>
            </div>
            {data.can_edit && (
              <>
                <button onClick={() => { setEditing(s.name); setValue('') }} className="text-[11.5px] text-gray-400 hover:text-[var(--ws-ink)]">Replace</button>
                <button onClick={() => remove(s)} className="text-gray-600 hover:text-red-300" aria-label={`Delete ${s.name}`}><Trash2 className="h-3.5 w-3.5" /></button>
              </>
            )}
          </li>
        ))}
      </ul>
      {data.can_edit && data.configured && (
        <form onSubmit={save} className="space-y-2 rounded-xl border border-[var(--ws-line)]/[0.07] p-3">
          <p className="text-[12.5px] text-[var(--ws-ink)]">{editing ? `New value for ${editing}` : 'Add a secret'}</p>
          <div className="flex gap-2">
            {!editing && (
              <input value={name} onChange={e => setName(e.target.value.toUpperCase().replace(/[^A-Z0-9_]/g, '_'))}
                placeholder="API_TOKEN" className="ws-field h-9 w-2/5 px-3 font-mono text-[12.5px]" />
            )}
            <input type="password" value={value} onChange={e => setValue(e.target.value)} placeholder="Value" autoComplete="off"
              className="ws-field h-9 min-w-0 flex-1 px-3 font-mono text-[12.5px]" />
            <button disabled={busy || !value || (!editing && !name)} className={cn(ui.btnPrimary, 'h-9 px-4')}>
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} Save
            </button>
          </div>
          {editing && <button type="button" onClick={() => setEditing(null)} className="text-[11.5px] text-gray-500 hover:text-[var(--ws-ink)]">Cancel</button>}
        </form>
      )}
      {error && <p className="text-[12px] text-red-300">{error}</p>}
    </div>
  )
}

function Tables() {
  const [data, setData] = useState<{ items: TableInfo[]; can_edit: boolean; max_rows: number } | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [rows, setRows] = useState<TableRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = () => workflowsApi.tables().then(setData).catch(e => setError(e.message))
  useEffect(() => { load() }, [])
  useEffect(() => {
    setRows(null)
    if (open) workflowsApi.tableRows(open).then(r => setRows(r.items)).catch(e => setError(e.message))
  }, [open])

  const drop = async (name: string) => {
    if (!(await confirmAction(`Delete the table ${name} and all its rows?`))) return
    try {
      await workflowsApi.deleteTable(name)
      setOpen(null)
      load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete')
    }
  }

  if (!data) return error ? <p className="text-[12.5px] text-red-300">{error}</p> : <Loader2 className="h-4 w-4 animate-spin text-gray-500" />
  if (open) {
    return (
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <button onClick={() => setOpen(null)} className="flex items-center gap-1 text-[12.5px] text-gray-400 hover:text-[var(--ws-ink)]"><ChevronLeft className="h-3.5 w-3.5" /> Tables</button>
          {data.can_edit && <button onClick={() => drop(open)} className={cn(ui.btnDanger, 'h-7 px-3 text-[12px]')}>Delete table</button>}
        </div>
        <p className="font-mono text-[13px] text-[var(--ws-ink)]">{open}</p>
        {!rows ? <Loader2 className="h-4 w-4 animate-spin text-gray-500" /> : (
          <ul className="space-y-1.5">
            {rows.map(r => (
              <li key={r.id} className="rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.02] p-2.5">
                <p className="mb-1 text-[10.5px] text-gray-500">{r.key ? <span className="font-mono text-gray-300">{r.key} · </span> : null}{new Date(r.updated_at).toLocaleString()}</p>
                <pre className="max-h-32 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] text-gray-300">{JSON.stringify(r.data, null, 2)}</pre>
              </li>
            ))}
            {rows.length === 0 && <li className="text-[12.5px] text-gray-600">Empty.</li>}
          </ul>
        )}
      </div>
    )
  }
  return (
    <div className="space-y-4">
      <p className="text-[12.5px] leading-relaxed text-gray-500">
        Tables are filled by <span className="text-gray-300">Save to table</span> steps and read by <span className="text-gray-300">Read from table</span> steps.
        Up to {data.max_rows.toLocaleString()} rows per workspace.
      </p>
      <ul className="space-y-1.5">
        {data.items.length === 0 && <li className="text-[12.5px] text-gray-600">No tables yet.</li>}
        {data.items.map(t => (
          <li key={t.name}>
            <button onClick={() => setOpen(t.name)} className="flex w-full items-center gap-3 rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-overlay)]/[0.02] px-3 py-2 text-left hover:border-[var(--ws-line)]/15">
              <Table2 className="h-3.5 w-3.5 text-[var(--ws-accent-soft)]" />
              <span className="flex-1 font-mono text-[12.5px] text-[var(--ws-ink)]">{t.name}</span>
              <span className="text-[11.5px] text-gray-500">{t.rows} row{t.rows === 1 ? '' : 's'}</span>
            </button>
          </li>
        ))}
      </ul>
      {error && <p className="text-[12px] text-red-300">{error}</p>}
    </div>
  )
}
