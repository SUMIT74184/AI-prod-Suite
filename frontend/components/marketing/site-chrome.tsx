'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { Menu, X } from 'lucide-react'
import { useUser } from '@clerk/nextjs'
import { cn } from '@/lib/utils'
import { AuthActions } from './auth-actions'

const NAV = [
  { label: 'Agents', href: '/#agents' },
  { label: 'Pipeline', href: '/#pipeline' },
  { label: 'Modules', href: '/#modules' },
  { label: 'Research', href: '/#research' },
  { label: 'Docs', href: '/modules/code-reviewer/docs' },
]

export function Logo({ className }: { className?: string }) {
  return (
    <Link href="/" className={cn('flex items-center gap-2.5 transition-opacity hover:opacity-80', className)}>
      <img src="/logo.svg?v=3" alt="" width={32} height={32} className="h-8 w-8 [image-rendering:pixelated]" />
      <img src="/wordmark.svg?v=3" alt="ProdSuite" width={126} height={23} className="h-auto w-[126px] [image-rendering:pixelated]" />
    </Link>
  )
}

export function SiteNav() {
  const [scrolled, setScrolled] = useState(false)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  return (
    <header className={cn('fixed inset-x-0 top-0 z-50 border-b transition-colors duration-200', scrolled || open ? 'border-white/[0.06] bg-[#0a0a0a]/90 backdrop-blur-md' : 'border-transparent')}>
      <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-6">
        <Logo />
        <nav className="hidden items-center gap-1 lg:flex">
          {NAV.map(n => (
            <Link key={n.label} href={n.href} className="rounded-md px-3 py-1.5 text-[13.5px] text-gray-400 transition-colors hover:text-white">
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="hidden items-center gap-2 lg:flex">
          <AuthActions />
        </div>
        <button onClick={() => setOpen(o => !o)} className="rounded-lg p-2 text-gray-300 lg:hidden" aria-label="Toggle menu" aria-expanded={open}>
          {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
        </button>
      </div>
      {open && (
        <div className="border-t border-white/[0.07] px-4 pb-6 pt-2 lg:hidden">
          {NAV.map(n => (
            <Link key={n.label} href={n.href} onClick={() => setOpen(false)} className="block border-b border-white/[0.05] py-3 text-[15px] text-gray-300">
              {n.label}
            </Link>
          ))}
          <div className="mt-5 flex items-center gap-3 [&>a]:flex-1">
            <AuthActions variant="mobile" onNavigate={() => setOpen(false)} />
          </div>
        </div>
      )}
    </header>
  )
}

const FOOTER_COLS = [
  { title: 'Modules', links: [['Research Assistant', '/modules/research-assistant'], ['Code Reviewer', '/modules/code-reviewer'], ['Web Research Agent', '/modules/web-research-agent'], ['Workflow Automation', '/modules/workflow-automation'], ['Prompt Library', '/modules/prompts']] },
  { title: 'Developers', links: [['Reviewer docs', '/modules/code-reviewer/docs'], ['Integrations', '/modules/code-reviewer/integrations'], ['CLI · ai-reviewer', '/modules/code-reviewer/docs']] },
  { title: 'Product', links: [['Agent architecture', '/#agents'], ['Review pipeline', '/#pipeline'], ['Research principles', '/#research']] },
  { title: 'Account', links: [['Sign in', '/sign-in'], ['Create account', '/sign-up'], ['Settings', '/modules/settings']] },
]

export function SiteFooter() {
  const { isLoaded, isSignedIn } = useUser()
  const columns = FOOTER_COLS.map(col => col.title === 'Account'
    ? { ...col, links: !isLoaded ? [] : isSignedIn
      ? [['Open workspace', '/modules'], ['Settings', '/modules/settings']]
      : col.links }
    : col)
  return (
    <footer className="border-t border-white/[0.06] bg-[#0a0a0a]">
      <div className="mx-auto max-w-6xl px-6 pb-10 pt-16">
        <div className="grid grid-cols-2 gap-x-8 gap-y-12 sm:grid-cols-4 lg:grid-cols-[1.4fr_repeat(4,1fr)]">
          <div className="col-span-2 sm:col-span-4 lg:col-span-1">
            <Logo />
            <p className="mt-5 max-w-[300px] text-[14px] leading-relaxed text-gray-500">
              Specialist AI agents for code review and research.
            </p>
          </div>
          {columns.map(col => (
            <div key={col.title}>
              <h4 className="mb-4 text-[13px] font-medium text-gray-300">{col.title}</h4>
              <ul className="space-y-2.5">
                {col.links.map(([label, href]) => (
                  <li key={label}>
                    <Link href={href} className="text-[13.5px] text-gray-500 transition-colors hover:text-white">
                      {label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="mt-16 flex flex-col items-center justify-between gap-3 border-t border-white/[0.06] pt-6 sm:flex-row">
          <p className="text-[12.5px] text-gray-600">© {new Date().getFullYear()} ProdSuite</p>
          <p className="text-[12.5px] text-gray-600">Built with LangGraph, FastAPI and Next.js</p>
        </div>
      </div>
    </footer>
  )
}
