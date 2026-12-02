'use client'

import { useEffect, useState } from 'react'

/** Per-device display preferences (Settings → Appearance), kept in localStorage. */
export interface Appearance {
  theme: ThemeMode
  backgroundColor: string | null
  accentColor: string
  scale: number            // interface size: 0.9, 1, 1.1 or 1.25
  reduceMotion: boolean
}

export type ThemeMode = 'dark' | 'light' | 'system'
export type ResolvedTheme = Exclude<ThemeMode, 'system'>

const KEY = 'prodsuite.appearance'
const EVENT = 'prodsuite:appearance'
export const SIDEBAR_KEY = 'prodsuite.sidebar.collapsed'
export const SIDEBAR_EVENT = 'prodsuite:sidebar'
export const SCALES = [
  { value: 0.9, label: 'Compact' },
  { value: 1, label: 'Default' },
  { value: 1.1, label: 'Large' },
  { value: 1.25, label: 'Larger' },
]
export const DEFAULT_ACCENT = '#ff7a17'
export const ACCENT_COLORS = [
  { label: 'Orange', value: DEFAULT_ACCENT },
  { label: 'Blue', value: '#3b82f6' },
  { label: 'Violet', value: '#8b5cf6' },
  { label: 'Rose', value: '#f43f5e' },
  { label: 'Emerald', value: '#10b981' },
  { label: 'Amber', value: '#f59e0b' },
]
const DEFAULTS: Appearance = { theme: 'dark', backgroundColor: null, accentColor: DEFAULT_ACCENT, scale: 1, reduceMotion: false }

/** Accept only complete hex colors before persisting or using a CSS value. */
export function normalizeAccent(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const hex = value.trim().replace(/^#/, '')
  if (/^[\da-f]{3}$/i.test(hex)) return `#${hex.split('').map(c => c + c).join('').toLowerCase()}`
  return /^[\da-f]{6}$/i.test(hex) ? `#${hex.toLowerCase()}` : null
}

function luminanceOf(rgb: number[]) {
  const linear = rgb.map(c => c / 255 <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4)
  return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722
}

export function backgroundTheme(color: string): ResolvedTheme {
  const hex = normalizeAccent(color) || '#0a0a0a'
  return luminanceOf([1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16))) > 0.179 ? 'light' : 'dark'
}

/** Actual canvas, sidebar, card, and menu backgrounds derived from a custom color. */
export function backgroundTokens(color: string): Record<string, string> {
  const hex = normalizeAccent(color) || '#0a0a0a'
  const rgb = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16))
  const light = backgroundTheme(hex) === 'light'
  const blend = (target: number, amount: number) => `#${rgb.map(c => Math.round(c + (target - c) * amount).toString(16).padStart(2, '0')).join('')}`
  const card = blend(light ? 255 : 0, light ? 0.22 : 0.04)
  const inset = blend(light ? 255 : 0, light ? 0.05 : 0.2)
  const raised = blend(light ? 255 : 0, light ? 0.35 : 0.1)
  const ink = light ? '#000000' : '#ffffff'
  const tokens: Record<string, string> = {
    '--background': hex, '--foreground': ink, '--card': card, '--card-foreground': ink,
    '--popover': raised, '--popover-foreground': ink, '--sidebar': inset,
    '--ws-ink': ink, '--ws-panel-top': card, '--ws-panel-bottom': hex,
  }
  for (const surface of ['0a0a0a', '0a0a0b']) tokens[`--ws-surface-${surface}`] = hex
  for (const surface of ['070708', '09090a', '0d0e10', '101216']) tokens[`--ws-surface-${surface}`] = inset
  for (const surface of ['0b0b0c', '0c0d0f', '0d0d0f', '151515']) tokens[`--ws-surface-${surface}`] = card
  for (const surface of ['111113', '111316', '181a1f']) tokens[`--ws-surface-${surface}`] = raised
  // Preserve a quiet text hierarchy while keeping custom backgrounds readable.
  const canvasLuminance = luminanceOf(rgb)
  for (const shade of [50, 100, 200, 300, 400, 500, 600]) {
    let amount = 1 - shade / 2000
    let text = blend(light ? 0 : 255, amount)
    const contrast = () => {
      const lum = luminanceOf([1, 3, 5].map(i => parseInt(text.slice(i, i + 2), 16)))
      return (Math.max(lum, canvasLuminance) + 0.05) / (Math.min(lum, canvasLuminance) + 0.05)
    }
    while (contrast() < 4.5 && amount < 1) {
      amount = Math.min(1, amount + 0.05)
      text = blend(light ? 0 : 255, amount)
    }
    tokens[`--color-gray-${shade}`] = text
  }
  return tokens
}

export function accentTokens(color: string, theme: ResolvedTheme = 'dark', backgroundColor?: string | null) {
  const hex = normalizeAccent(color) || DEFAULT_ACCENT
  const rgb = [1, 3, 5].map(start => parseInt(hex.slice(start, start + 2), 16))
  const luminance = luminanceOf(rgb)
  // Use the higher contrast foreground for filled buttons, including very dark custom colors.
  const foreground = luminance > 0.179 ? '#000000' : '#ffffff'
  let textRgb = rgb.map(c => Math.round(c + (255 - c) * 0.6))
  if (theme === 'light') {
    textRgb = [...rgb]
    const canvas = normalizeAccent(backgroundColor) || '#edeae2'
    const canvasLuminance = luminanceOf([1, 3, 5].map(i => parseInt(canvas.slice(i, i + 2), 16)))
    while ((canvasLuminance + 0.05) / (luminanceOf(textRgb) + 0.05) < 4.5) {
      textRgb = textRgb.map(c => Math.floor(c * 0.85))
    }
  } else if (normalizeAccent(backgroundColor)) {
    const canvas = normalizeAccent(backgroundColor)!
    const canvasLuminance = luminanceOf([1, 3, 5].map(i => parseInt(canvas.slice(i, i + 2), 16)))
    while ((luminanceOf(textRgb) + 0.05) / (canvasLuminance + 0.05) < 4.5 && textRgb.some(c => c < 255)) {
      textRgb = textRgb.map(c => Math.min(255, Math.ceil(c + (255 - c) * 0.15)))
    }
  }
  const soft = theme === 'dark' && !backgroundColor && hex === DEFAULT_ACCENT ? '#ffc285' : `#${textRgb.map(c => c.toString(16).padStart(2, '0')).join('')}`
  return { accent: hex, soft, foreground, rgb: rgb.join(','), softRgb: [1, 3, 5].map(start => parseInt(soft.slice(start, start + 2), 16)).join(',') }
}

export function readAppearance(): Appearance {
  if (typeof window === 'undefined') return DEFAULTS
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || '{}') ?? {}
    return {
      theme: saved.theme === 'light' || saved.theme === 'system' ? saved.theme : 'dark',
      backgroundColor: normalizeAccent(saved.backgroundColor),
      accentColor: normalizeAccent(saved.accentColor) || DEFAULT_ACCENT,
      scale: SCALES.some(s => s.value === saved.scale) ? saved.scale : DEFAULTS.scale,
      reduceMotion: saved.reduceMotion === true,
    }
  } catch {
    return DEFAULTS
  }
}

/** Follow OS changes while System is selected, without replacing the saved choice. */
export function useResolvedTheme(mode: ThemeMode): ResolvedTheme {
  const [systemTheme, setSystemTheme] = useState<ResolvedTheme>('dark')
  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const sync = () => setSystemTheme(media.matches ? 'dark' : 'light')
    sync()
    media.addEventListener('change', sync)
    return () => media.removeEventListener('change', sync)
  }, [])
  return mode === 'system' ? systemTheme : mode
}

export function saveAppearance(next: Appearance) {
  localStorage.setItem(KEY, JSON.stringify({ ...next, accentColor: normalizeAccent(next.accentColor) || DEFAULT_ACCENT }))
  window.dispatchEvent(new Event(EVENT))
}

/** The current preferences, updated when they change in this tab or another one. */
export function useAppearance(): Appearance {
  const [value, setValue] = useState<Appearance>(DEFAULTS)
  useEffect(() => {
    const load = () => setValue(readAppearance())
    load()
    window.addEventListener(EVENT, load)
    window.addEventListener('storage', load)
    return () => {
      window.removeEventListener(EVENT, load)
      window.removeEventListener('storage', load)
    }
  }, [])
  // Reduced motion is a class on <html> so it also covers menus rendered outside the app shell
  useEffect(() => {
    document.documentElement.classList.toggle('reduce-motion', value.reduceMotion)
  }, [value.reduceMotion])
  return value
}

export function setSidebarCollapsed(collapsed: boolean) {
  localStorage.setItem(SIDEBAR_KEY, collapsed ? '1' : '0')
  window.dispatchEvent(new Event(SIDEBAR_EVENT))
}
