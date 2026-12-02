import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { accentTokens, backgroundTheme, backgroundTokens, DEFAULT_ACCENT, normalizeAccent, readAppearance, saveAppearance } from '../appearance'

function luminance(hex: string) {
  const rgb = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
  const linear = rgb.map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722
}

function contrast(a: string, b: string) {
  const values = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (values[0] + 0.05) / (values[1] + 0.05)
}

describe('appearance preferences', () => {
  let saved: string | null
  const events = new EventTarget()

  beforeEach(() => {
    saved = null
    vi.stubGlobal('window', events)
    vi.stubGlobal('localStorage', {
      getItem: () => saved,
      setItem: (_key: string, value: string) => { saved = value },
    })
  })
  afterEach(() => vi.unstubAllGlobals())

  it('preserves existing size and motion settings when upgrading old preferences', () => {
    saved = JSON.stringify({ scale: 1.25, reduceMotion: true })
    expect(readAppearance()).toEqual({ scale: 1.25, reduceMotion: true, theme: 'dark', backgroundColor: null, accentColor: DEFAULT_ACCENT })
  })

  it.each(['null', 'invalid json', '{"accentColor":"url(example.com)","scale":999}'])('recovers from invalid saved preferences: %s', value => {
    saved = value
    expect(readAppearance()).toEqual({ scale: 1, reduceMotion: false, theme: 'dark', backgroundColor: null, accentColor: DEFAULT_ACCENT })
  })

  it('persists custom colors with other preferences and notifies the current tab', () => {
    const listener = vi.fn()
    events.addEventListener('prodsuite:appearance', listener)
    saveAppearance({ scale: 1.1, reduceMotion: true, theme: 'dark', backgroundColor: null, accentColor: '#ABC' })
    expect(readAppearance()).toEqual({ scale: 1.1, reduceMotion: true, theme: 'dark', backgroundColor: null, accentColor: '#aabbcc' })
    expect(listener).toHaveBeenCalledOnce()
    events.removeEventListener('prodsuite:appearance', listener)
  })

  it('applies a custom background to the canvas and derives all supporting surfaces', () => {
    const tokens = backgroundTokens('#e3e9dd')
    expect(tokens['--ws-surface-0a0a0a']).toBe('#e3e9dd')
    expect(tokens['--background']).toBe('#e3e9dd')
    expect(tokens['--ws-surface-070708']).not.toBe('#070708')
    expect(tokens['--ws-surface-111113']).not.toBe('#111113')
    expect(backgroundTheme('#e3e9dd')).toBe('light')
    expect(backgroundTheme('#171f2d')).toBe('dark')
    saved = JSON.stringify({ backgroundColor: '#E3E9DD', theme: 'light' })
    expect(readAppearance().backgroundColor).toBe('#e3e9dd')
  })

  it('normalizes shorthand and rejects incomplete or unsafe colors', () => {
    expect(normalizeAccent(' ABC ')).toBe('#aabbcc')
    for (const color of ['#12345', '#xyz', 'red', 'var(--color)', '', null]) {
      expect(normalizeAccent(color)).toBeNull()
    }
  })

  it.each(['light', 'dark', 'system'])('persists the selected %s mode', theme => {
    saved = JSON.stringify({ theme })
    expect(readAppearance().theme).toBe(theme)
  })

  it('falls back to dark for unsupported theme values', () => {
    saved = JSON.stringify({ theme: 'invalid' })
    expect(readAppearance().theme).toBe('dark')
  })

  it.each(['#ffffff', '#ffff00', '#ff7a17', '#000000', '#3b82f6'])('keeps accent text readable on the warm light background: %s', color => {
    const text = accentTokens(color, 'light').soft
    expect((luminance('#edeae2') + 0.05) / (luminance(text) + 0.05)).toBeGreaterThanOrEqual(4.5)
  })

  it.each(['#e3e9dd', '#171f2d', '#777777', '#707070', '#ffffff', '#000000'])('keeps text readable across custom background surfaces: %s', background => {
    const tokens = backgroundTokens(background)
    const surfaces = ['--background', '--card', '--popover', '--sidebar']
    for (const surface of surfaces) {
      expect(contrast(tokens[surface], tokens['--color-gray-500'])).toBeGreaterThanOrEqual(4.5)
    }
    for (const accent of ['#000000', '#ffffff', DEFAULT_ACCENT]) {
      const text = accentTokens(accent, backgroundTheme(background), background).soft
      expect(contrast(background, text)).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('selects readable foregrounds for light and dark custom button colors', () => {
    expect(accentTokens('#ffffff').foreground).toBe('#000000')
    expect(accentTokens('#000000').foreground).toBe('#ffffff')
    expect(accentTokens('#000000').soft).toBe('#999999')
    expect(accentTokens('invalid').accent).toBe(DEFAULT_ACCENT)
  })
})
