import clsx from 'clsx'
import { X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { Button, type ButtonVariant } from './Button'
import { ErrorBox } from './states'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'
/** Open dialogs, outermost first: only the last one reacts to Esc and traps Tab. */
const stack: symbol[] = []

/** Focus moves into the dialog, stays there, and returns to whatever opened it. */
export function useDialogFocus(open: boolean, panel: RefObject<HTMLElement | null>, onClose: () => void) {
  const close = useRef(onClose)
  close.current = onClose
  // Read during render, before any autoFocus field inside the dialog takes focus.
  const opener = useRef<HTMLElement | null>(null)
  const wasOpen = useRef(false)
  if (open && !wasOpen.current) opener.current = document.activeElement as HTMLElement | null
  wasOpen.current = open

  useEffect(() => {
    if (!open) return
    const me = Symbol('dialog')
    stack.push(me)
    const returnTo = opener.current
    const node = panel.current
    if (node && !node.contains(document.activeElement)) node.focus()
    const key = (e: KeyboardEvent) => {
      if (stack[stack.length - 1] !== me || !panel.current) return
      if (e.key === 'Escape') { e.preventDefault(); close.current(); return }
      if (e.key !== 'Tab') return
      const all = [...panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null)
      if (!all.length) { e.preventDefault(); return }
      const first = all[0], last = all[all.length - 1], at = document.activeElement
      if (e.shiftKey && (at === first || at === panel.current)) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && (at === last || !panel.current.contains(at))) { e.preventDefault(); first.focus() }
    }
    window.addEventListener('keydown', key)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', key)
      stack.splice(stack.indexOf(me), 1)
      document.body.style.overflow = overflow
      if (returnTo?.isConnected) returnTo.focus()
    }
  }, [open, panel])
}

interface OverlayProps { open: boolean; title: string; onClose: () => void; children: ReactNode; wide?: boolean; footer?: ReactNode; subtitle?: ReactNode }

function Dialog({ open, title, subtitle, onClose, children, wide, footer, side }: OverlayProps & { side: boolean }) {
  const panel = useRef<HTMLDivElement>(null)
  useDialogFocus(open, panel, onClose)
  if (!open) return null
  return createPortal(
    <div className={clsx('fixed inset-0 z-[60] flex bg-ink-900/45', side ? 'justify-end' : 'items-start justify-center overflow-y-auto p-3 sm:p-8')} onMouseDown={(e) => { if (side && e.target === e.currentTarget) onClose() }}>
      <div ref={panel} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}
        className={clsx('flex w-full flex-col bg-white shadow-xl outline-none', side ? clsx('h-full', wide ? 'max-w-3xl' : 'max-w-md') : clsx('my-auto rounded-xl border border-ink-100', wide ? 'max-w-4xl' : 'max-w-xl'))}>
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-ink-100 px-5 py-4">
          <div className="min-w-0">
            <h2 className="break-words text-lg font-semibold text-ink-900">{title}</h2>
            {subtitle && <div className="mt-0.5 text-[13px] text-ink-500">{subtitle}</div>}
          </div>
          <button type="button" onClick={onClose} className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-ink-500 hover:bg-muted hover:text-ink-900" aria-label="Đóng"><X className="h-[18px] w-[18px]" /></button>
        </header>
        <div className={clsx('p-5', side && 'min-h-0 flex-1 overflow-y-auto')}>{children}</div>
        {footer && <footer className={clsx('flex shrink-0 flex-wrap justify-end gap-2 border-t border-ink-100 bg-subtle px-5 py-3', !side && 'rounded-b-xl')}>{footer}</footer>}
      </div>
    </div>,
    document.body,
  )
}

export const Modal = (p: OverlayProps) => <Dialog {...p} side={false} />
/** Side panel for a quick look at one record without leaving the list. */
export const Drawer = (p: OverlayProps) => <Dialog {...p} side />

export function ConfirmDialog({ title, children, confirmLabel = 'Xóa', cancelLabel = 'Hủy', variant = 'danger', loading, error, onConfirm, onClose }:
  { title: string; children: ReactNode; confirmLabel?: string; cancelLabel?: string; variant?: ButtonVariant; loading?: boolean; error?: unknown; onConfirm: () => void; onClose: () => void }) {
  return (
    <Modal open title={title} onClose={onClose} footer={(<><Button variant="secondary" onClick={onClose}>{cancelLabel}</Button><Button variant={variant} loading={loading} onClick={onConfirm}>{confirmLabel}</Button></>)}>
      <div className="space-y-3 text-sm"><div>{children}</div><ErrorBox error={error} /></div>
    </Modal>
  )
}

export interface Ask { title: string; body: ReactNode; confirmLabel: string; variant?: ButtonVariant; onConfirm: () => void }

/**
 * `const [ask, dialog] = useConfirm()`: call `ask(...)` from the button, render `{dialog}` once. The dialog closes on
 * confirm; progress and errors stay where the action already shows them.
 */
export function useConfirm(): [(a: Ask) => void, ReactNode] {
  const [pending, setPending] = useState<Ask | null>(null)
  const dialog = pending && (
    <ConfirmDialog title={pending.title} confirmLabel={pending.confirmLabel} variant={pending.variant ?? 'primary'} cancelLabel="Chưa, quay lại"
      onClose={() => setPending(null)} onConfirm={() => { setPending(null); pending.onConfirm() }}>{pending.body}</ConfirmDialog>
  )
  return [setPending, dialog]
}
