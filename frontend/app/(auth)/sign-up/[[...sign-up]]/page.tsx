import Link from 'next/link'
import { SignUp } from '@clerk/nextjs'
import { AuthShell } from '@/components/marketing/auth-shell'
import { embeddedAuthAppearance } from '@/lib/clerk-appearance'

export default function SignUpPage() {
  return (
    <AuthShell
      eyebrow="Join the lab"
      title={
        <>
          Assemble your <span className="text-[#ffc285]">agent team.</span>
        </>
      }
      subtitle="Create a workspace for research, code review and automation."
      footer={
        <>
          Already have an account?{' '}
          <Link href="/sign-in" className="text-white underline decoration-white/20 underline-offset-4 transition-colors hover:decoration-[#ff7a17]">
            Sign in
          </Link>
        </>
      }
    >
      <SignUp
        routing="path"
        path="/sign-up"
        signInUrl="/sign-in"
        fallbackRedirectUrl="/modules/research-assistant"
        appearance={embeddedAuthAppearance}
      />
    </AuthShell>
  )
}
