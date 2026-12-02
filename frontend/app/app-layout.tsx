'use client'

import { ReactNode, Suspense, useCallback, useState } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { Lock } from 'lucide-react'
import Sidebar from '@/components/layout/sidebar'
import TopBar from '@/components/layout/topbar'
import { MODULES } from '@/components/layout/nav'
import { ui } from '@/components/workspace/kit'
import { WorkspaceProvider, useWorkspace } from '@/lib/workspace'
import { PolicyProvider, usePolicy } from '@/lib/policy'
import { useAppearance } from '@/lib/appearance'
import { AppearanceSync } from '@/components/feedback/appearance-sync'

const GATED = [...MODULES.map(m => ({ id: m.id, href: m.href, label: m.label })), { id: 'prompts', href: '/modules/prompts', label: 'Prompt library' }]

/** Shows a notice instead of a module an owner turned off (the API refuses it too). */
function ModuleGate({ children }: { children: ReactNode }) {
  const pathname = usePathname()
  const { blocked } = usePolicy()
  const { current } = useWorkspace()
  const mod = GATED.find(m => pathname.startsWith(m.href) && blocked.includes(m.id))
  if (!mod) return <>{children}</>
  return (
    <div className="flex h-full flex-col items-center justify-center px-6 text-center">
      <Lock className="h-6 w-6 text-gray-500" />
      <h1 className="mt-4 text-[19px] text-[var(--ws-ink)]">{mod.label} is turned off</h1>
      <p className="mt-2 max-w-md text-[13.5px] leading-relaxed text-gray-400">
        An owner of {current?.name ?? 'this workspace'} turned this module off for members in Parental controls. Ask them
        to turn it on, or switch to another workspace.
      </p>
      <Link href="/modules" className={`${ui.btnOutline} mt-6`}>Back to dashboard</Link>
    </div>
  )
}

export default function AppLayout({ children }: { children: ReactNode }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const closeMenu = useCallback(() => setMenuOpen(false), [])
  const { scale } = useAppearance()

  return (
    <WorkspaceProvider>
      <AppearanceSync />
      <PolicyProvider>
        <div
          className="flex flex-col bg-[var(--ws-surface-0a0a0a)] font-sans text-[var(--ws-ink)] selection:bg-[var(--ws-accent)]/30"
          // Interface size: zoom the whole shell and shrink its height to match, so it still fills the window
          style={{ zoom: scale, height: `${100 / scale}vh` }}
        >
          <TopBar onMenu={() => setMenuOpen(true)} />
          <div className="flex min-h-0 flex-1">
            {/* useSearchParams in the sidebar needs a Suspense boundary */}
            <Suspense fallback={<div className="hidden w-[248px] shrink-0 border-r border-[var(--ws-line)]/[0.06] bg-[var(--ws-surface-070708)] md:block" />}>
              <Sidebar mobileOpen={menuOpen} onClose={closeMenu} />
            </Suspense>
            <main className="flex min-w-0 flex-1 flex-col overflow-hidden">
              <ModuleGate>{children}</ModuleGate>
            </main>
          </div>
        </div>
      </PolicyProvider>
    </WorkspaceProvider>
  )
}
