'use client'

import Link from 'next/link'
import { useUser, UserButton } from '@clerk/nextjs'
import { ArrowRight } from 'lucide-react'

type Variant = 'nav' | 'mobile' | 'hero' | 'cta'
const primary = 'inline-flex items-center justify-center gap-2 rounded-md bg-white font-medium text-black transition-colors hover:bg-neutral-200'
const secondary = 'rounded-md text-gray-400 transition-colors hover:text-white'
const styles: Record<Variant, { primary: string; secondary: string }> = {
  nav: { primary: `${primary} h-8 px-3.5 text-[13.5px]`, secondary: `${secondary} px-3 py-1.5 text-[13.5px]` },
  mobile: { primary: `${primary} px-4 py-2.5 text-sm`, secondary: `${secondary} border border-white/[0.12] px-4 py-2.5 text-center text-sm` },
  hero: { primary: `${primary} h-10 px-4 text-[14px]`, secondary: '' },
  cta: { primary: `${primary} h-10 px-4 text-[14px]`, secondary: `${secondary} inline-flex h-10 items-center border border-white/[0.12] bg-white/[0.02] px-4 text-[14px] font-medium text-white hover:bg-white/[0.06]` },
}

/** Wait for Clerk before offering account actions, avoiding a signed-out flash. */
export function AuthActions({ variant = 'nav', onNavigate }: { variant?: Variant; onNavigate?: () => void }) {
  const { isLoaded, isSignedIn } = useUser()
  const style = styles[variant]
  if (!isLoaded) return <span className={`${style.primary} pointer-events-none opacity-40`} role="status">Loading…</span>
  if (isSignedIn) return (
    <>
      <Link href="/modules" onClick={onNavigate} className={style.primary}>
        Open workspace <ArrowRight className="h-3.5 w-3.5" />
      </Link>
      {(variant === 'nav' || variant === 'mobile') && <UserButton appearance={{ elements: { avatarBox: 'h-7 w-7' } }} />}
    </>
  )
  const signIn = <Link href="/sign-in" onClick={onNavigate} className={style.secondary}>Sign in</Link>
  return (
    <>
      {(variant === 'nav' || variant === 'mobile') && signIn}
      <Link href="/sign-up" onClick={onNavigate} className={style.primary}>
        {variant === 'cta' ? 'Create workspace' : 'Get started'}
        {variant === 'hero' && <ArrowRight className="h-4 w-4" />}
      </Link>
      {variant === 'cta' && signIn}
    </>
  )
}
