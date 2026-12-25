import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, X, XCircle } from 'lucide-react'
import { useEffect, useSyncExternalStore, type ReactNode } from 'react'

export type ToastTone = 'success' | 'warning' | 'danger'
interface Item { id: number; tone: ToastTone; text: ReactNode }

let items: Item[] = []
let seq = 0
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())
const dismiss = (id: number) => { items = items.filter((t) => t.id !== id); emit() }

function push(tone: ToastTone, text: ReactNode) {
  const id = ++seq
  // A repeated message replaces the one on screen (new timer) instead of stacking.
  items = [...items.filter((t) => !(typeof text === 'string' && t.text === text && t.tone === tone)).slice(-3), { id, tone, text }]
  emit()
  window.setTimeout(() => dismiss(id), tone === 'success' ? 6000 : 10000)
}

/** Call only after the server has confirmed the change. */
export const toast = {
  success: (text: ReactNode) => push('success', text),
  warning: (text: ReactNode) => push('warning', text),
  error: (text: ReactNode) => push('danger', text),
}

/** Declarative form for pages that keep the result message in state. */
export function Toast({ message, tone = 'success' }: { message: ReactNode; tone?: ToastTone }) {
  useEffect(() => { if (message) push(tone, message) }, [message, tone])
  return null
}

/** Pass to a "show the result" callback. Empty text is ignored, so pages can still call it to clear. */
export const toastResult = (text: string) => { if (text) toast.success(text) }

export function Toaster() {
  const list = useSyncExternalStore((l) => { listeners.add(l); return () => { listeners.delete(l) } }, () => items)
  return (
    <div className="pointer-events-none fixed inset-x-4 bottom-4 z-[80] flex flex-col items-end gap-2 sm:left-auto sm:w-96" role="region" aria-label="Thông báo thao tác" aria-live="polite">
      {list.map((t) => {
        const Icon = t.tone === 'success' ? CheckCircle2 : t.tone === 'warning' ? AlertTriangle : XCircle
        return (
          <div key={t.id} role="status" className="pointer-events-auto flex w-full items-start gap-3 rounded-xl border border-ink-100 bg-white p-4 shadow-xl">
            <span className={clsx('grid h-7 w-7 shrink-0 place-items-center rounded-full', t.tone === 'success' ? 'bg-success-bg text-success' : t.tone === 'warning' ? 'bg-warning-bg text-warning' : 'bg-danger-bg text-danger')}><Icon className="h-4 w-4" aria-hidden /></span>
            <div className="min-w-0 flex-1 pt-0.5 text-sm text-ink-800"><span className="sr-only">{t.tone === 'success' ? 'Thành công: ' : t.tone === 'warning' ? 'Cần chú ý: ' : 'Thất bại: '}</span>{t.text}</div>
            <button type="button" onClick={() => dismiss(t.id)} aria-label="Đóng thông báo" className="rounded-md p-1 text-ink-500 hover:bg-muted"><X className="h-4 w-4" /></button>
          </div>
        )
      })}
    </div>
  )
}
