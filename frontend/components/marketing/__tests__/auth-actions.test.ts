import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthActions } from '../auth-actions'
import { SiteFooter } from '../site-chrome'

const session = vi.hoisted(() => ({ isLoaded: true, isSignedIn: false }))
vi.mock('@clerk/nextjs', () => ({
  useUser: () => session,
  UserButton: () => createElement('button', { 'aria-label': 'Account menu' }),
}))
vi.mock('next/link', () => ({
  default: ({ children, ...props }: { children: ReactNode; href: string }) => createElement('a', props, children),
}))

beforeEach(() => { session.isLoaded = true; session.isSignedIn = false })

describe('landing page account actions', () => {
  for (const variant of ['nav', 'mobile', 'hero', 'cta'] as const) {
    it(`opens the workspace instead of authentication in ${variant}`, () => {
      session.isSignedIn = true
      const html = renderToStaticMarkup(createElement(AuthActions, { variant }))
      expect(html).toContain('href="/modules"')
      expect(html).toContain('Open workspace')
      expect(html).not.toContain('/sign-in')
      expect(html).not.toContain('/sign-up')
      expect(html.includes('Account menu')).toBe(variant === 'nav' || variant === 'mobile')
    })
  }

  it('offers sign-in and sign-up to signed-out visitors', () => {
    const html = renderToStaticMarkup(createElement(AuthActions))
    expect(html).toContain('href="/sign-in"')
    expect(html).toContain('href="/sign-up"')
    expect(html).not.toContain('Open workspace')
  })

  it('waits for Clerk without flashing signed-out links', () => {
    session.isLoaded = false
    const html = renderToStaticMarkup(createElement(AuthActions))
    expect(html).toContain('Loading…')
    expect(html).not.toContain('href=')
  })

  it('replaces footer authentication links for signed-in visitors', () => {
    session.isSignedIn = true
    const html = renderToStaticMarkup(createElement(SiteFooter))
    expect(html).toContain('Open workspace')
    expect(html).not.toContain('/sign-in')
    expect(html).not.toContain('/sign-up')
    expect(html).toContain('/modules/settings')
  })

  it('keeps footer authentication links for signed-out visitors', () => {
    const html = renderToStaticMarkup(createElement(SiteFooter))
    expect(html).toContain('href="/sign-in"')
    expect(html).toContain('href="/sign-up"')
  })
})
