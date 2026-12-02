'use client'

import { Suspense } from 'react'
import { useSearchParams } from 'next/navigation'
import WorkflowEditor from './workflow-editor'
import WorkflowLibrary from '@/components/workflow/workflow-library'

export const dynamic = 'force-dynamic'

function WorkflowScreen() {
  const params = useSearchParams()
  return params.has('workflow') || params.has('new')
    ? <WorkflowEditor />
    : <WorkflowLibrary />
}

export default function WorkflowAutomationPage() {
  return <Suspense fallback={<p className="p-6 text-gray-400" role="status">Loading workflows…</p>}>
    <WorkflowScreen />
  </Suspense>
}
