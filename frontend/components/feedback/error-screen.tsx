'use client'

import { ArrowLeft, ArrowRight, Compass, RefreshCw, TriangleAlert } from 'lucide-react'
import { AppearanceSync } from './appearance-sync'
import { ui } from '@/components/workspace/kit'

export function ErrorScreen({ code, retry, reference }: { code: '404' | '500'; retry?: () => void; reference?: string }) {
  const missing = code === '404'
  const Icon = missing ? Compass : TriangleAlert
  return <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-[var(--ws-surface-0a0a0a)] px-6 py-16 font-sans text-[var(--ws-ink)]">
    <AppearanceSync />
    <div aria-hidden="true" className="lab-grid-bg pointer-events-none absolute inset-0 opacity-40" />
    <div className="relative w-full max-w-xl">
      <a href="/" className="inline-flex items-center gap-2 text-sm font-medium tracking-tight"><span className="h-2 w-2 rounded-full bg-[var(--ws-accent)]" />ProdSuite</a>
      <section className="ws-panel mt-8 p-7 sm:p-10">
        <div className="flex items-center justify-between gap-4">
          <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-[var(--ws-accent-soft)]">{missing ? 'Page not found' : 'Something went wrong'}</span>
          <Icon className="h-5 w-5 text-gray-500" strokeWidth={1.5} />
        </div>
        <p aria-hidden="true" className="mt-5 text-[96px] leading-none tracking-[-0.07em] text-[var(--ws-ink)]/15 sm:text-[128px]">{code}</p>
        <h1 className="mt-6 text-2xl tracking-tight sm:text-3xl">{missing ? 'This path leads somewhere else.' : 'Let’s get you back on track.'}</h1>
        <p className="mt-3 max-w-md text-sm leading-6 text-gray-400">{missing ? 'The page may have moved, or the link may be incomplete. Your workspace is a good place to start again.' : 'We couldn’t load this part of ProdSuite. Try again, or return to your workspace.'}</p>
        <div className="mt-7 flex flex-wrap gap-3">
          {retry && <button type="button" onClick={retry} className={ui.btnPrimary}><RefreshCw className="h-4 w-4" />Try again</button>}
          <a href="/modules" className={retry ? ui.btnOutline : ui.btnPrimary}>Go to workspace<ArrowRight className="h-4 w-4" /></a>
          <a href="/" className={ui.btnOutline}><ArrowLeft className="h-4 w-4" />Home</a>
        </div>
        {reference && <p className="mt-6 break-all font-mono text-[11px] text-gray-500">Reference: {reference}</p>}
      </section>
      <p className="mt-5 font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500">ProdSuite / {missing ? 'Navigation' : 'Recovery'}</p>
    </div>
  </main>
}
