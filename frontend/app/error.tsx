'use client'

import { ErrorScreen } from '@/components/feedback/error-screen'

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <ErrorScreen code="500" retry={reset} reference={error.digest} />
}
