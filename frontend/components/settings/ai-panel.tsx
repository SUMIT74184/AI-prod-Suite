'use client'

import { confirmAction } from '@/components/feedback/dialogs'

import { FormEvent, useEffect, useId, useState } from 'react'
import { AlertTriangle, Check, ExternalLink, KeyRound, Loader2, Plus, RefreshCw, Server, Trash2, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MonoLabel, ui } from '@/components/workspace/kit'
import { Toggle } from '@/components/settings/parental-panel'
import { aiApi, forgetKeyModels, keyModels, type AIChoice, type AIKey, type AIModel, type AIOverview } from '@/lib/ai'

type Notice = { ok: boolean; text: string } | null

const INCLUDED = '__included__'
const SAME = '__default__'

function NoticeLine({ notice }: { notice: Notice }) {
  if (!notice) return null
  return (
    <p role="status" className={cn('text-[13px]', notice.ok ? 'text-emerald-300' : 'text-red-300')}>
      {notice.text}
    </p>
  )
}

/** A model name: pick from the key's list or type any id the provider accepts. */
function ModelInput({ keyId, value, onChange, label }: { keyId: string; value: string; onChange: (v: string) => void; label: string }) {
  const listId = useId()
  const [models, setModels] = useState<AIModel[]>([])
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let live = true
    setLoading(true)
    keyModels(keyId)
      .then(m => live && setModels(m))
      .catch(() => live && setModels([]))
      .finally(() => live && setLoading(false))
    return () => { live = false }
  }, [keyId])

  return (
    <>
      <input
        list={listId}
        value={value}
        onChange={e => onChange(e.target.value)}
        aria-label={label}
        spellCheck={false}
        placeholder={loading ? 'Loading models…' : models.length ? `Pick or type a model (${models.length} available)` : 'Type the model name'}
        className="ws-field h-9 w-full min-w-0 px-3 font-mono text-[12.5px]"
      />
      <datalist id={listId}>
        {models.map(m => (
          <option key={m.id} value={m.id}>{m.name !== m.id ? m.name : undefined}</option>
        ))}
      </datalist>
    </>
  )
}

/** Included models or a model on one of the keys; for modules also "same as the default". */
function ChoicePicker({ data, value, onChange, label, allowSame }: {
  data: AIOverview
  value: AIChoice | null | undefined          // undefined: same as default (modules only)
  onChange: (v: AIChoice | null | undefined) => void
  label: string
  allowSame?: boolean
}) {
  const selected = value === undefined ? SAME : value === null || !value.key_id ? INCLUDED : value.key_id
  const pick = (v: string) => {
    if (v === SAME) onChange(undefined)
    else if (v === INCLUDED) onChange(null)
    else onChange({ key_id: v, model: value && value.key_id === v ? value.model : '' })
  }
  const included = data.platform.available
  return (
    <div className="grid gap-2 sm:grid-cols-[minmax(0,220px)_minmax(0,1fr)]">
      <select value={selected} onChange={e => pick(e.target.value)} aria-label={label} className="ws-field h-9 w-full px-2.5 text-[13px]">
        {allowSame && <option value={SAME}>Same as the default</option>}
        {(included || selected === INCLUDED) && (
          <option value={INCLUDED} disabled={!included}>Included models{included ? '' : ' (not offered)'}</option>
        )}
        {data.keys.map(k => (
          <option key={k.id} value={k.id}>{k.label}{k.label === k.provider_name ? '' : ` · ${k.provider_name}`}</option>
        ))}
      </select>
      {value && value.key_id ? (
        <ModelInput keyId={value.key_id} value={value.model} onChange={model => onChange({ key_id: value.key_id, model })} label={`${label}: model`} />
      ) : (
        <p className="flex items-center text-[12.5px] text-gray-500">
          {selected === SAME ? 'Uses whatever the default is.' : included ? data.platform.label : 'Add a key below to choose a model.'}
        </p>
      )}
    </div>
  )
}

function Status({ data }: { data: AIOverview }) {
  return (
    <section className="ws-panel p-6">
      <MonoLabel index="01">AI models</MonoLabel>
      <h2 className="mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">Which model each module uses</h2>
      <p className="mt-1 max-w-2xl text-[13px] leading-relaxed text-gray-500">
        Use the included models, or bring your own API key from Anthropic, OpenAI, Google Gemini, Mistral, DeepSeek, OpenRouter, Groq,
        xAI, Together or any OpenAI-compatible endpoint. Requests on your key are billed by that provider to your account.
      </p>
      <ul className="mt-5 divide-y divide-[var(--ws-line)]/[0.05]">
        {data.modules.map(m => {
          const s = data.current[m.id]
          return (
            <li key={m.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
              <span className="text-[13.5px] text-gray-200">{m.label}</span>
              <span className="flex min-w-0 items-center gap-2">
                <span className={cn('truncate text-[12.5px]', s?.ok ? 'text-gray-400' : 'text-red-300')}>{s?.description}</span>
                {s?.ok && (
                  <span className={cn(ui.chip, s.own_key && 'border-[var(--ws-accent)]/30 text-[var(--ws-accent-soft)]')}>
                    {s.own_key ? (s.fallback ? 'Your key · fallback on' : 'Your key') : 'Included'}
                  </span>
                )}
              </span>
            </li>
          )
        })}
      </ul>
      <p className="mt-3 text-[12px] text-gray-600">
        The Prompt library picks a model for each test run; your keys&apos; models appear in its model list.
      </p>
    </section>
  )
}

function Choices({ data, onSaved }: { data: AIOverview; onSaved: (o: AIOverview) => void }) {
  const [def, setDef] = useState<AIChoice | null>(data.default)
  const [mods, setMods] = useState<Record<string, AIChoice | null | undefined>>({})
  const [fallback, setFallback] = useState(data.fallback_to_platform)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<Notice>(null)

  const keyIds = data.keys.map(k => k.id).join(',')
  useEffect(() => {
    setDef(data.default)
    setMods(Object.fromEntries(data.modules.map(m => {
      const c = data.module_choices[m.id]
      return [m.id, c === undefined ? undefined : c.key_id ? c : null]
    })))
    setFallback(data.fallback_to_platform)
  }, [data.updated_at, keyIds]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setNotice(null)
    try {
      const module_choices: Record<string, AIChoice | null> = {}
      for (const [id, c] of Object.entries(mods)) {
        if (c === undefined) continue
        module_choices[id] = c ?? { key_id: null, model: '' }
      }
      const out = await aiApi.saveSettings({ default: def, module_choices, fallback_to_platform: fallback })
      onSaved(out)
      setNotice({ ok: true, text: 'Saved. New requests use these models right away.' })
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Could not save' })
    } finally {
      setBusy(false)
    }
  }

  const usesOwnKey = !!def?.key_id || Object.values(mods).some(c => c && c.key_id)

  return (
    <form onSubmit={save} className="ws-panel space-y-6 p-6">
      <div>
        <h3 className="text-[16px] tracking-tight text-[var(--ws-ink)]">Default model</h3>
        <p className="mt-1 text-[13px] text-gray-500">Used by every module unless you choose something else for it below.</p>
        <div className="mt-3">
          <ChoicePicker data={data} value={def} onChange={v => setDef(v ?? null)} label="Default model" />
        </div>
      </div>

      <div>
        <h3 className="text-[16px] tracking-tight text-[var(--ws-ink)]">Per module</h3>
        <p className="mt-1 text-[13px] text-gray-500">
          For example a strong model for code review and a cheaper one for flashcards and summaries.
        </p>
        <div className="mt-3 space-y-3">
          {data.modules.map(m => (
            <div key={m.id} className="grid gap-2 md:grid-cols-[150px_minmax(0,1fr)] md:items-center">
              <span className="text-[13px] text-gray-300">{m.label}</span>
              <ChoicePicker
                data={data}
                value={mods[m.id]}
                onChange={v => setMods(s => ({ ...s, [m.id]: v }))}
                label={`${m.label} model`}
                allowSame
              />
            </div>
          ))}
        </div>
      </div>

      {data.platform.available && (
        <div className="flex items-start justify-between gap-4 border-t border-[var(--ws-line)]/[0.06] pt-5">
          <div>
            <h3 className="text-[15px] tracking-tight text-[var(--ws-ink)]">If your key fails, use the included models</h3>
            <p className="mt-1 max-w-xl text-[13px] text-gray-500">
              When your key is rejected, out of credit, rate limited or its provider is down, the request runs on the included models
              instead of failing. A wrong model name is never covered up this way.
            </p>
          </div>
          <Toggle label="Fall back to the included models" checked={fallback} onChange={setFallback} disabled={!usesOwnKey} />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy} className={ui.btnPrimary}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Save models
        </button>
        <NoticeLine notice={notice} />
      </div>
    </form>
  )
}

function KeyRow({ k, canEdit, onChange }: { k: AIKey; canEdit: boolean; onChange: (o: AIOverview) => void }) {
  const [replacing, setReplacing] = useState(false)
  const [newKey, setNewKey] = useState('')
  const [busy, setBusy] = useState<'test' | 'save' | 'delete' | null>(null)
  const [notice, setNotice] = useState<Notice>(null)

  const test = async () => {
    setBusy('test')
    setNotice(null)
    try {
      forgetKeyModels(k.id)
      const r = await aiApi.test(k.id)
      setNotice(r.ok ? { ok: true, text: `Works. ${r.models ?? 0} models available.` } : { ok: false, text: r.error || 'The test failed.' })
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'The test failed.' })
    } finally {
      setBusy(null)
    }
  }

  const replace = async (e: FormEvent) => {
    e.preventDefault()
    setBusy('save')
    setNotice(null)
    try {
      const r = await aiApi.updateKey(k.id, { api_key: newKey.trim() })
      forgetKeyModels(k.id)
      onChange(r.overview)
      setReplacing(false)
      setNewKey('')
      setNotice(r.warning ? { ok: false, text: r.warning } : { ok: true, text: 'Key replaced.' })
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Could not replace the key.' })
    } finally {
      setBusy(null)
    }
  }

  const remove = async () => {
    if (!(await confirmAction(`Remove the key “${k.label}”? Modules that use it go back to the default model.`))) return
    setBusy('delete')
    try {
      onChange(await aiApi.deleteKey(k.id))
      forgetKeyModels(k.id)
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Could not remove the key.' })
      setBusy(null)
    }
  }

  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--ws-line)]/[0.08] text-gray-400">
            <KeyRound className="h-4 w-4" strokeWidth={1.75} />
          </span>
          <div className="min-w-0">
            <p className="truncate text-[13.5px] text-gray-100">
              {k.label} {k.label !== k.provider_name && <span className="text-gray-500">· {k.provider_name}</span>}
            </p>
            <p className="truncate font-mono text-[11.5px] text-gray-500">
              {k.hint}{k.base_url ? ` · ${k.base_url}` : ''}
            </p>
          </div>
          {!k.readable && (
            <span className="inline-flex items-center gap-1 text-[12px] text-amber-300">
              <AlertTriangle className="h-3.5 w-3.5" /> Can&apos;t be read. Paste it again
            </span>
          )}
        </div>
        {canEdit && (
          <div className="flex items-center gap-1.5">
            <button type="button" onClick={test} disabled={!!busy} className={ui.btnOutline}>
              {busy === 'test' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />} Test
            </button>
            <button type="button" onClick={() => setReplacing(r => !r)} disabled={!!busy} className={ui.btnOutline}>
              Replace key
            </button>
            <button type="button" onClick={remove} disabled={!!busy} className={ui.iconBtn} aria-label={`Remove ${k.label}`} title="Remove">
              {busy === 'delete' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />}
            </button>
          </div>
        )}
      </div>
      {replacing && (
        <form onSubmit={replace} className="mt-3 flex flex-wrap items-center gap-2 pl-11">
          <input
            type="password"
            autoComplete="off"
            value={newKey}
            onChange={e => setNewKey(e.target.value)}
            placeholder="Paste the new key"
            aria-label={`New key for ${k.label}`}
            className="ws-field h-9 min-w-[260px] flex-1 px-3 font-mono text-[12.5px]"
            required
          />
          <button type="submit" disabled={busy === 'save' || !newKey.trim()} className={ui.btnPrimary}>
            {busy === 'save' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Save
          </button>
        </form>
      )}
      {notice && <div className="mt-2 pl-11"><NoticeLine notice={notice} /></div>}
    </li>
  )
}

function AddKey({ data, onAdded, onCancel }: { data: AIOverview; onAdded: (o: AIOverview, notice: Notice) => void; onCancel: () => void }) {
  const [provider, setProvider] = useState(data.providers[0]?.id ?? 'anthropic')
  const [apiKey, setApiKey] = useState('')
  const [label, setLabel] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const spec = data.providers.find(p => p.id === provider)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await aiApi.addKey({
        provider,
        api_key: apiKey.trim(),
        label: label.trim() || undefined,
        base_url: spec?.needs_base_url ? baseUrl.trim() : undefined,
      })
      const chooseHint = r.overview.default?.key_id ? '' : ' Choose it as the default model above to start using it.'
      onAdded(r.overview, r.warning
        ? { ok: false, text: `Saved “${r.key.label}”. ${r.warning}` }
        : { ok: true, text: `Added “${r.key.label}”: ${r.models.length} models available.${chooseHint}` })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not add the key')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="mt-4 rounded-xl border border-[var(--ws-line)]/[0.08] bg-[var(--ws-overlay)]/[0.015] p-4">
      <div className="flex items-center justify-between">
        <p className="text-[14px] text-[var(--ws-ink)]">Add an API key</p>
        <button type="button" onClick={onCancel} className={ui.iconBtn} aria-label="Cancel"><X className="h-4 w-4" /></button>
      </div>
      <div className="mt-3 flex flex-wrap gap-1.5" role="radiogroup" aria-label="Provider">
        {data.providers.map(p => (
          <button
            key={p.id}
            type="button"
            role="radio"
            aria-checked={provider === p.id}
            onClick={() => setProvider(p.id)}
            className={cn(
              'rounded-full border px-3 py-1 text-[12.5px] transition-colors',
              provider === p.id
                ? 'border-[var(--ws-accent)]/50 bg-[var(--ws-accent)]/10 text-[var(--ws-ink)]'
                : 'border-[var(--ws-line)]/[0.1] text-gray-400 hover:text-[var(--ws-ink)]'
            )}
          >
            {p.name}
          </button>
        ))}
      </div>
      {spec && (spec.note || spec.key_url) && (
        <p className="mt-3 text-[12.5px] leading-relaxed text-gray-500">
          {spec.note}{' '}
          {spec.key_url && (
            <a href={spec.key_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-gray-300 underline-offset-2 hover:underline">
              Get a key <ExternalLink className="h-3 w-3" />
            </a>
          )}
        </p>
      )}
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {spec?.needs_base_url && (
          <label className="sm:col-span-2">
            <span className={cn(ui.mono, 'mb-1.5 block')}>Base URL</span>
            <input value={baseUrl} onChange={e => setBaseUrl(e.target.value)} required placeholder="https://your-router.example.com/v1"
              spellCheck={false} className="ws-field h-9 w-full px-3 font-mono text-[12.5px]" />
          </label>
        )}
        <label>
          <span className={cn(ui.mono, 'mb-1.5 block')}>API key</span>
          <input type="password" autoComplete="off" value={apiKey} onChange={e => setApiKey(e.target.value)} required
            placeholder={spec?.key_prefix ? `${spec.key_prefix}…` : 'Paste the key'} className="ws-field h-9 w-full px-3 font-mono text-[12.5px]" />
        </label>
        <label>
          <span className={cn(ui.mono, 'mb-1.5 block')}>Name (optional)</span>
          <input value={label} onChange={e => setLabel(e.target.value)} maxLength={60} placeholder={spec?.name}
            className="ws-field h-9 w-full px-3 text-[13px]" />
        </label>
      </div>
      <p className="mt-2 text-[12px] text-gray-600">
        The key is checked with the provider, then stored encrypted. Nobody, you included, can see it again; you can replace it.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy || !apiKey.trim()} className={ui.btnPrimary}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Check and add
        </button>
        {error && <p role="alert" className="text-[13px] text-red-300">{error}</p>}
      </div>
    </form>
  )
}

function Keys({ data, onChange }: { data: AIOverview; onChange: (o: AIOverview) => void }) {
  const [adding, setAdding] = useState(false)
  const [notice, setNotice] = useState<Notice>(null)
  const full = data.keys.length >= data.max_keys

  return (
    <section className="ws-panel p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-[16px] tracking-tight text-[var(--ws-ink)]">API keys</h3>
          <p className="mt-1 text-[13px] text-gray-500">
            {data.can_edit
              ? 'Keys belong to this workspace: everyone in it uses them through the modules. Only owners can add, test or remove them, and the keys themselves are never shown again.'
              : 'Added by the workspace owners. Only owners can add or change keys.'}
          </p>
        </div>
        {data.can_edit && !adding && (
          <button type="button" onClick={() => { setAdding(true); setNotice(null) }}
            disabled={!data.encryption_configured || full} className={ui.btnOutline}>
            <Plus className="h-3.5 w-3.5" /> Add key
          </button>
        )}
      </div>

      {!data.encryption_configured && data.can_edit && (
        <p className="mt-4 flex items-start gap-2 rounded-lg border border-amber-400/20 bg-amber-500/[0.05] px-3 py-2 text-[12.5px] text-amber-200/90">
          <Server className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          The server can&apos;t store keys until SECRETS_ENCRYPTION_KEY is set in backend/.env.
        </p>
      )}

      {data.keys.length === 0 && !adding && (
        <p className="mt-4 text-[13px] text-gray-500">
          No keys yet.{data.platform.available ? ' The workspace uses the included models.' : ' Add one so the workspace can use AI.'}
        </p>
      )}

      {data.keys.length > 0 && (
        <ul className="mt-3 divide-y divide-[var(--ws-line)]/[0.05]">
          {data.keys.map(k => <KeyRow key={k.id} k={k} canEdit={data.can_edit} onChange={onChange} />)}
        </ul>
      )}

      {adding && (
        <AddKey
          data={data}
          onCancel={() => setAdding(false)}
          onAdded={(o, n) => { onChange(o); setNotice(n); setAdding(false) }}
        />
      )}
      {notice && <div className="mt-3"><NoticeLine notice={notice} /></div>}
    </section>
  )
}

export default function AIPanel() {
  const [data, setData] = useState<AIOverview | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    aiApi.overview().then(setData).catch(e => setError(e instanceof Error ? e.message : 'Could not load AI settings'))
  }, [])

  if (error) {
    return (
      <section className="ws-panel p-6">
        <p className="text-[13px] text-red-300">{error}</p>
      </section>
    )
  }
  if (!data) {
    return (
      <section className="ws-panel p-6">
        <Loader2 className="h-4 w-4 animate-spin text-gray-500" />
      </section>
    )
  }

  return (
    <div className="space-y-6">
      <Status data={data} />
      {data.can_edit && <Choices data={data} onSaved={setData} />}
      <Keys data={data} onChange={setData} />
    </div>
  )
}
