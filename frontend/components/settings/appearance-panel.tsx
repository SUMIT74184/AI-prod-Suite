'use client'

import { useEffect, useState } from 'react'
import { Check, Monitor, Moon, RotateCcw, Sun } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MonoLabel } from '@/components/workspace/kit'
import { Toggle } from '@/components/settings/parental-panel'
import { ACCENT_COLORS, DEFAULT_ACCENT, accentTokens, backgroundTheme, normalizeAccent, SCALES, SIDEBAR_EVENT, SIDEBAR_KEY, readAppearance, saveAppearance, setSidebarCollapsed, useAppearance, useResolvedTheme } from '@/lib/appearance'

function Row({ title, hint, children }: { title: string; hint: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-4 py-4">
      <div className="min-w-0">
        <p className="text-[14px] text-gray-200">{title}</p>
        <p className="mt-0.5 text-[12.5px] text-gray-500">{hint}</p>
      </div>
      {children}
    </div>
  )
}

/** Display preferences for this browser. Nothing here is sent to the server. */
export default function AppearancePanel() {
  const appearance = useAppearance()
  const resolvedTheme = useResolvedTheme(appearance.theme)
  const [collapsed, setCollapsed] = useState(false)
  const [hexDraft, setHexDraft] = useState<string | null>(null)
  const [saveError, setSaveError] = useState('')
  const [backgroundDraft, setBackgroundDraft] = useState<string | null>(null)

  useEffect(() => {
    const load = () => setCollapsed(localStorage.getItem(SIDEBAR_KEY) === '1')
    load()
    window.addEventListener(SIDEBAR_EVENT, load)
    return () => window.removeEventListener(SIDEBAR_EVENT, load)
  }, [])

  const update = (patch: Partial<typeof appearance>) => {
    try {
      saveAppearance({ ...readAppearance(), ...patch })
      setSaveError('')
    } catch {
      setSaveError('Could not save your preferences. Allow browser storage and try again.')
    }
  }
  const chooseColor = (color: string) => {
    setHexDraft(null)
    update({ accentColor: color })
  }
  const chooseBackground = (color: string) => {
    setBackgroundDraft(null)
    update({ backgroundColor: color, theme: backgroundTheme(color) })
  }
  const backgroundValue = appearance.backgroundColor ?? (resolvedTheme === 'light' ? '#edeae2' : '#0a0a0a')
  const backgroundHex = backgroundDraft ?? backgroundValue
  const hexValue = hexDraft ?? appearance.accentColor
  const invalidHex = normalizeAccent(hexValue) === null
  const colors = accentTokens(appearance.accentColor, resolvedTheme, appearance.backgroundColor)
  const colorName = ACCENT_COLORS.find(c => c.value === appearance.accentColor)?.label ?? 'Custom'

  return (
    <section className="ws-panel p-6">
      <MonoLabel index="01">Appearance</MonoLabel>
      <h2 className="mt-2 text-[19px] tracking-tight text-[var(--ws-ink)]">How ProdSuite looks</h2>
      <p className="mt-1 text-[13px] text-gray-500">Make it yours. Changes apply instantly and are saved in this browser.</p>

      <fieldset className="mt-6 min-w-0">
        <legend className="text-[14px] text-gray-200">Color mode</legend>
        <p className="mt-1 text-[12.5px] text-gray-400">Soft light for a calm workspace, dark for dim surroundings, or follow your device.</p>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
          {([
            { value: 'light', label: 'Light', hint: 'Warm & gentle', icon: Sun, canvas: '#edeae2', panel: '#f6f3ec', ink: '#555b50' },
            { value: 'dark', label: 'Dark', hint: 'Quiet & focused', icon: Moon, canvas: '#0a0a0a', panel: '#191919', ink: '#9ca3af' },
            { value: 'system', label: 'System', hint: 'Match your device', icon: Monitor, canvas: 'linear-gradient(90deg, #edeae2 50%, #0a0a0a 50%)', panel: '#9b9b91', ink: '#72766c' },
          ] as const).map(mode => (
            <button type="button" key={mode.value} aria-pressed={appearance.theme === mode.value} onClick={() => { setBackgroundDraft(null); update({ theme: mode.value, backgroundColor: null }) }}
              className={cn('rounded-xl border p-3 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ws-accent-soft)]', appearance.theme === mode.value ? 'border-[var(--ws-accent-soft)] bg-[var(--ws-accent)]/5' : 'border-[var(--ws-line)]/10 hover:border-[var(--ws-line)]/25')}>
              <span aria-hidden="true" className="flex h-16 gap-2 overflow-hidden rounded-md border border-black/10 p-2" style={{ background: mode.canvas }}>
                <span className="w-4 rounded-sm" style={{ background: mode.ink, opacity: 0.2 }} />
                <span className="flex flex-1 flex-col gap-1.5 rounded-sm p-2" style={{ background: mode.panel }}>
                  <span className="h-1 w-2/3 rounded-full" style={{ background: mode.ink }} />
                  <span className="h-1 w-full rounded-full" style={{ background: mode.ink, opacity: 0.3 }} />
                  <span className="h-1 w-1/2 rounded-full" style={{ background: colors.accent }} />
                </span>
              </span>
              <span className="mt-3 flex items-center gap-2 text-[13px] text-gray-200"><mode.icon className="h-3.5 w-3.5" />{mode.label}{appearance.theme === mode.value && <Check className="ml-auto h-3.5 w-3.5 text-[var(--ws-accent-soft)]" />}</span>
              <span className="mt-1 block text-[11px] text-gray-500">{mode.hint}</span>
            </button>
          ))}
        </div>
      </fieldset>

      <fieldset className="mt-6 min-w-0 rounded-xl border border-[var(--ws-line)]/10 p-4">
        <legend className="px-1 text-[14px] text-gray-200">Workspace background</legend>
        <p className="text-[12.5px] text-gray-400">Change the full canvas, sidebar, cards, and menus. Text adjusts to your background.</p>
        <div className="mt-4 grid grid-cols-3 gap-2 sm:grid-cols-6">
          {[
            { label: 'Sand', color: '#edeae2' }, { label: 'Sage', color: '#e3e9dd' },
            { label: 'Mist', color: '#e2e8ed' }, { label: 'Lilac', color: '#e8e2ec' },
            { label: 'Charcoal', color: '#171a18' }, { label: 'Midnight', color: '#171f2d' },
          ].map(bg => (
            <button type="button" key={bg.color} aria-label={`${bg.label} background`} aria-pressed={backgroundValue === bg.color} onClick={() => chooseBackground(bg.color)} className="rounded-lg p-1 text-center text-[11px] text-gray-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ws-accent-soft)]">
              <span className="mb-2 flex h-10 items-center justify-center rounded-lg border border-black/10" style={{ backgroundColor: bg.color, color: backgroundTheme(bg.color) === 'light' ? '#34382f' : '#ffffff' }}>{backgroundValue === bg.color && <Check className="h-4 w-4" />}</span>
              {bg.label}
            </button>
          ))}
        </div>
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <div><label htmlFor="background-color" className="mb-2 block text-[12.5px] text-gray-300">Custom background</label>
            <input id="background-color" type="color" value={backgroundValue} onChange={e => chooseBackground(e.target.value)} className="h-10 w-12 cursor-pointer rounded-lg border border-[var(--ws-line)]/15 bg-transparent p-1" />
          </div>
          <form onSubmit={e => { e.preventDefault(); const color = normalizeAccent(backgroundHex); if (color) chooseBackground(color) }}>
            <label htmlFor="background-hex" className="mb-2 block text-[12.5px] text-gray-300">Hex code</label>
            <div className="flex gap-2">
              <input id="background-hex" value={backgroundHex} onChange={e => setBackgroundDraft(e.target.value)} aria-invalid={!normalizeAccent(backgroundHex)} aria-describedby={!normalizeAccent(backgroundHex) ? 'background-error' : undefined} spellCheck={false} maxLength={7} className="ws-field h-10 w-28 px-3 font-mono text-[13px]" />
              <button type="submit" disabled={!normalizeAccent(backgroundHex)} className="rounded-lg border border-[var(--ws-line)]/15 px-3 text-[12.5px] text-gray-200 hover:bg-[var(--ws-overlay)]/5 disabled:opacity-40">Apply</button>
            </div>
            {!normalizeAccent(backgroundHex) && <p id="background-error" className="mt-2 text-[12px] text-red-300">Enter a complete hex color, such as #e3e9dd.</p>}
          </form>
          <button type="button" onClick={() => { setBackgroundDraft(null); update({ backgroundColor: null }) }} disabled={!appearance.backgroundColor} className="mb-2 inline-flex items-center gap-1.5 text-[12px] text-gray-400 hover:text-[var(--ws-ink)] disabled:opacity-40"><RotateCcw className="h-3 w-3" />Reset background</button>
        </div>
      </fieldset>

      <fieldset className="mt-6 min-w-0 rounded-xl border border-[var(--ws-line)]/[0.08] p-4">
        <legend className="px-1 text-[14px] text-gray-200">Accent color</legend>
        <p className="text-[12.5px] text-gray-400">Choose a color for highlights, active icons, and controls across your workspace.</p>
        <div className="mt-4 flex flex-wrap gap-3" aria-label="Accent color presets">
          {ACCENT_COLORS.map(color => (
            <button
              type="button"
              key={color.value}
              aria-label={`${color.label} accent`}
              aria-pressed={appearance.accentColor === color.value}
              onClick={() => chooseColor(color.value)}
              className="flex flex-col items-center gap-2 rounded-lg p-1 text-[11px] text-gray-400 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--ws-line)]"
            >
              <span
                className={cn('flex h-9 w-9 items-center justify-center rounded-full border border-[var(--ws-line)]/20', appearance.accentColor === color.value && 'ring-2 ring-[var(--ws-line)] ring-offset-4 ring-offset-[var(--ws-surface-151515)]')}
                style={{ backgroundColor: color.value, color: accentTokens(color.value).foreground }}
              >
                {appearance.accentColor === color.value && <Check className="h-4 w-4" />}
              </span>
              {color.label}
            </button>
          ))}
        </div>

        <div className="mt-5 flex flex-wrap items-start gap-3">
          <div>
            <label htmlFor="custom-accent" className="mb-2 block text-[12.5px] text-gray-300">Custom color</label>
            <input
              id="custom-accent"
              type="color"
              value={appearance.accentColor}
              onChange={e => chooseColor(e.target.value)}
              className="h-10 w-12 cursor-pointer rounded-lg border border-[var(--ws-line)]/15 bg-transparent p-1"
            />
          </div>
          <form onSubmit={e => { e.preventDefault(); const color = normalizeAccent(hexValue); if (color) chooseColor(color) }}>
            <label htmlFor="accent-hex" className="mb-2 block text-[12.5px] text-gray-300">Hex code</label>
            <div className="flex gap-2">
              <input
                id="accent-hex"
                value={hexValue}
                onChange={e => setHexDraft(e.target.value)}
                aria-invalid={invalidHex}
                aria-describedby={invalidHex ? 'accent-hex-error' : undefined}
                spellCheck={false}
                maxLength={7}
                className="ws-field h-10 w-28 px-3 font-mono text-[13px]"
              />
              <button type="submit" disabled={invalidHex} className="rounded-lg border border-[var(--ws-line)]/15 px-3 text-[12.5px] text-gray-200 hover:bg-[var(--ws-overlay)]/5 disabled:cursor-not-allowed disabled:opacity-40">Apply</button>
            </div>
            {invalidHex && <p id="accent-hex-error" className="mt-2 text-[12px] text-red-300">Enter a hex color, such as #3b82f6.</p>}
          </form>
        </div>

        <div className="mt-5 rounded-xl border border-[var(--ws-line)]/[0.06] bg-[var(--ws-surface-070708)] p-4">
          <p className="mb-3 font-mono text-[10px] uppercase tracking-widest text-gray-500">Live preview</p>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="flex items-center gap-2 text-[13px]" style={{ color: colors.soft }}>
              <Check className="h-4 w-4" /> Your workspace, your color
            </span>
            <span className="rounded-full px-4 py-1.5 text-[12px] font-medium" style={{ backgroundColor: colors.accent, color: colors.foreground }}>Selected</span>
          </div>
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p role="status" className="text-[12px] text-gray-400">{colorName} · {appearance.accentColor.toUpperCase()}</p>
          <button type="button" onClick={() => chooseColor(DEFAULT_ACCENT)} disabled={appearance.accentColor === DEFAULT_ACCENT} className="inline-flex items-center gap-1.5 text-[12px] text-gray-400 hover:text-[var(--ws-ink)] disabled:opacity-40">
            <RotateCcw className="h-3 w-3" /> Reset color
          </button>
        </div>
      </fieldset>
      {saveError && <p role="alert" className="mt-3 text-[12px] text-red-300">{saveError}</p>}

      <div className="mt-2 divide-y divide-[var(--ws-line)]/[0.05]">
        <Row title="Interface size" hint="Makes text and controls smaller or larger.">
          <div className="flex rounded-lg border border-[var(--ws-line)]/[0.08] p-0.5" role="radiogroup" aria-label="Interface size">
            {SCALES.map(s => (
              <button
                key={s.value}
                role="radio"
                aria-checked={appearance.scale === s.value}
                onClick={() => update({ scale: s.value })}
                className={cn(
                  'rounded-md px-3 py-1 text-[12.5px]',
                  appearance.scale === s.value ? 'bg-[var(--ws-overlay)]/[0.08] text-[var(--ws-ink)]' : 'text-gray-400 hover:text-[var(--ws-ink)]'
                )}
              >
                {s.label}
              </button>
            ))}
          </div>
        </Row>

        <Row title="Reduce motion" hint="Turns off animations and transitions. Loading spinners still turn.">
          <Toggle label="Reduce motion" checked={appearance.reduceMotion} onChange={v => update({ reduceMotion: v })} />
        </Row>

        <Row title="Collapsed sidebar" hint="Show only icons in the left sidebar. Same as its Collapse button.">
          <Toggle label="Collapsed sidebar" checked={collapsed} onChange={setSidebarCollapsed} />
        </Row>
      </div>
    </section>
  )
}
