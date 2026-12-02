'use client'

import './globals.css'
import { ErrorScreen } from '@/components/feedback/error-screen'

export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <html lang="en" className="dark"><body><ErrorScreen code="500" retry={reset} reference={error.digest} /></body></html>
}
