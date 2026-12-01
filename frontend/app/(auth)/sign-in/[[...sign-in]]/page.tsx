import Link from 'next/link'
import { SignIn } from '@clerk/nextjs'
import { AuthShell } from '@/components/marketing/auth-shell'
import { embeddedAuthAppearance } from '@/lib/clerk-appearance'

export default function SignInPage() {
  return (
    <AuthShell
      eyebrow="Welcome back"
      title={
        <>
          Resume your <span className="text-[#ffc285]">research.</span>
        </>
      }
      subtitle="Sign in to your ProdSuite workspace. Your agents kept your context."
      footer={
        <>
          New to ProdSuite?{' '}
          <Link href="/sign-up" className="text-white underline decoration-white/20 underline-offset-4 transition-colors hover:decoration-[#ff7a17]">
            Create an account
          </Link>
        </>
      }
    >
      <SignIn
        routing="path"
        path="/sign-in"
        signUpUrl="/sign-up"
        fallbackRedirectUrl="/modules/research-assistant"
        appearance={embeddedAuthAppearance}
      />
    </AuthShell>
  )
}
