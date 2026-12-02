'use client'

import { useEffect } from 'react'
import { accentTokens, backgroundTokens, useAppearance, useResolvedTheme } from '@/lib/appearance'

export function AppearanceSync() {
  const { accentColor, theme, backgroundColor } = useAppearance()
  const resolvedTheme = useResolvedTheme(theme)

  useEffect(() => {
    const root = document.documentElement
    const previousScheme = root.style.colorScheme
    const wasDark = root.classList.contains('dark')
    root.dataset.workspaceTheme = resolvedTheme
    root.classList.toggle('dark', resolvedTheme === 'dark')
    root.style.colorScheme = resolvedTheme
    return () => {
      delete root.dataset.workspaceTheme
      root.classList.toggle('dark', wasDark)
      root.style.colorScheme = previousScheme
    }
  }, [resolvedTheme])

  useEffect(() => {
    if (!backgroundColor) return
    const style = document.documentElement.style
    const tokens = backgroundTokens(backgroundColor)
    for (const [key, value] of Object.entries(tokens)) style.setProperty(key, value)
    return () => { for (const key of Object.keys(tokens)) style.removeProperty(key) }
  }, [backgroundColor])

  useEffect(() => {
    const { accent, soft, foreground, rgb, softRgb } = accentTokens(accentColor, resolvedTheme, backgroundColor)
    const style = document.documentElement.style
    style.setProperty('--ws-accent', accent)
    style.setProperty('--ws-accent-soft', soft)
    style.setProperty('--ws-accent-foreground', foreground)
    style.setProperty('--ws-accent-rgb', rgb)
    style.setProperty('--ws-accent-soft-rgb', softRgb)
    return () => {
      for (const name of ['--ws-accent', '--ws-accent-soft', '--ws-accent-foreground', '--ws-accent-rgb', '--ws-accent-soft-rgb']) style.removeProperty(name)
    }
  }, [accentColor, resolvedTheme, backgroundColor])

  return null
}
