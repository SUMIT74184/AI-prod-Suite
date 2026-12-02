'use client'

import { useEffect, useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { AlertTriangle, Info, X } from 'lucide-react'
import { ui } from '@/components/workspace/kit'

type Request = { message: string; confirm: boolean; resolve: (value: boolean) => void }
const queue: Request[] = []
let notify: (() => void) | undefined

function request(message: unknown, confirm: boolean): Promise<boolean> {
  return new Promise(resolve => {
    if (!notify) { resolve(false); return }
    queue.push({ message: typeof message === 'string' ? message : 'Something went wrong. Please try again.', confirm, resolve })
    notify()
  })
}

export const confirmAction = (message: string) => request(message, true)
export const showAlert = (message: unknown) => { void request(message, false) }

/** Shared app dialogs, including focus trapping, Escape, and focus restoration. */
export function DialogHost() {
  const [current, setCurrent] = useState<Request | null>(null)
  const active = useRef<Request | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const pathname = usePathname()
  const previousPath = useRef(pathname)
  const advance = () => {
    if (active.current) return
    active.current = queue.shift() ?? null
    setCurrent(active.current)
  }
  const finish = (accepted: boolean) => {
    dialog.current?.close()
    active.current?.resolve(accepted)
    active.current = null
    setCurrent(null)
    // Allow focus to return before the next queued dialog opens.
    queueMicrotask(() => notify?.())
  }
  useEffect(() => {
    notify = advance
    return () => {
      notify = undefined
      active.current?.resolve(false)
      active.current = null
      queue.splice(0).forEach(item => item.resolve(false))
    }
  }, [])
  useEffect(() => {
    if (previousPath.current !== pathname) {
      queue.splice(0).forEach(item => item.resolve(false))
      finish(false)
      previousPath.current = pathname
    }
  }, [pathname])
  useEffect(() => {
    if (!current) return
    const previous = document.activeElement as HTMLElement | null
    dialog.current?.showModal()
    return () => { if (previous?.isConnected) previous.focus() }
  }, [current])

  return <dialog ref={dialog} onCancel={event => { event.preventDefault(); finish(false) }}
    aria-labelledby="app-dialog-title" aria-describedby="app-dialog-message"
    className="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-[var(--ws-line)]/15 bg-[var(--ws-surface-111113)] p-0 text-[var(--ws-ink)] shadow-2xl backdrop:bg-black/55 backdrop:backdrop-blur-sm">
    {current && <div className="p-6">
      <div className="flex items-start justify-between gap-4">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-[var(--ws-line)]/10 bg-[var(--ws-overlay)]/5 text-[var(--ws-accent-soft)]">
          {current.confirm ? <AlertTriangle className="h-5 w-5" /> : <Info className="h-5 w-5" />}
        </span>
        <button type="button" onClick={() => finish(false)} aria-label="Close dialog" className={ui.iconBtn}><X className="h-4 w-4" /></button>
      </div>
      <h2 id="app-dialog-title" className="mt-4 text-xl tracking-tight">{current.confirm ? 'Confirm this action' : 'A quick heads-up'}</h2>
      <p id="app-dialog-message" className="mt-2 whitespace-pre-wrap break-words text-sm leading-6 text-gray-400">{current.message}</p>
      <div className="mt-6 flex justify-end gap-2">
        {current.confirm && <button autoFocus type="button" onClick={() => finish(false)} className={ui.btnOutline}>Cancel</button>}
        <button autoFocus={!current.confirm} type="button" onClick={() => finish(true)} className={current.confirm ? ui.btnDanger : ui.btnPrimary}>{current.confirm ? 'Confirm' : 'Got it'}</button>
      </div>
    </div>}
  </dialog>
}
