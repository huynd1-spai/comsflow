import clsx from 'clsx'
import { Check, Copy, MoreHorizontal, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { toast } from './Toast'

/** Copies an identifier exactly as stored (a string, so leading zeros stay). */
export function CopyButton({ value, label = 'mã' }: { value: string; label?: string }) {
  const [done, setDone] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      // http:// pages have no Clipboard API.
      const area = document.createElement('textarea')
      area.value = value
      area.style.position = 'fixed'
      area.style.opacity = '0'
      document.body.appendChild(area)
      area.select()
      const ok = document.execCommand('copy')
      area.remove()
      if (!ok) { toast.error(`Không sao chép được. Hãy bôi đen và sao chép ${label} thủ công.`); return }
    }
    setDone(true)
    window.setTimeout(() => setDone(false), 1500)
  }
  return (
    <button type="button" onClick={(e) => { e.stopPropagation(); void copy() }} aria-label={done ? `Đã sao chép ${label}` : `Sao chép ${label} ${value}`} title="Sao chép"
      className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-ink-500 hover:bg-muted hover:text-ink-900 max-md:h-9 max-md:w-9">
      {done ? <Check className="h-3.5 w-3.5 text-success" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
    </button>
  )
}

export interface MenuAction { label: string; icon?: LucideIcon; onSelect: () => void; danger?: boolean; disabled?: boolean }

/** "⋯" menu for the less frequent row actions. Arrow keys move, Esc closes and returns focus. */
export function ActionMenu({ label, actions }: { label: string; actions: (MenuAction | false | null | undefined)[] }) {
  const items = actions.filter(Boolean) as MenuAction[]
  const button = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null)
  const open = !!pos

  useEffect(() => {
    if (!open) return
    menu.current?.querySelector<HTMLButtonElement>('button:not([disabled])')?.focus()
    const outside = (e: Event) => { if (!menu.current?.contains(e.target as Node) && !button.current?.contains(e.target as Node)) setPos(null) }
    const scrolled = () => setPos(null)
    window.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', scrolled, true)
    return () => { window.removeEventListener('pointerdown', outside); window.removeEventListener('scroll', scrolled, true) }
  }, [open])

  if (!items.length) return null
  const toggle = () => {
    if (open) { setPos(null); return }
    const r = button.current!.getBoundingClientRect()
    const height = items.length * 40 + 10
    setPos({ top: r.bottom + height > window.innerHeight ? Math.max(8, r.top - height - 4) : r.bottom + 4, left: Math.max(8, r.right - 208) })
  }
  const keys = (e: React.KeyboardEvent) => {
    const all = [...menu.current!.querySelectorAll<HTMLButtonElement>('button:not([disabled])')]
    const at = all.indexOf(document.activeElement as HTMLButtonElement)
    if (e.key === 'ArrowDown') { e.preventDefault(); all[(at + 1) % all.length]?.focus() }
    if (e.key === 'ArrowUp') { e.preventDefault(); all[(at - 1 + all.length) % all.length]?.focus() }
    if (e.key === 'Escape' || e.key === 'Tab') { e.preventDefault(); e.stopPropagation(); setPos(null); button.current?.focus() }
  }
  return (
    <>
      <button ref={button} type="button" onClick={(e) => { e.stopPropagation(); toggle() }} aria-haspopup="menu" aria-expanded={open} aria-label={label}
        className="inline-grid h-8 w-8 place-items-center rounded-lg text-ink-500 hover:bg-muted hover:text-ink-900 max-md:h-10 max-md:w-10"><MoreHorizontal className="h-[18px] w-[18px]" aria-hidden /></button>
      {pos && createPortal(
        <div ref={menu} role="menu" aria-label={label} onKeyDown={keys} style={pos} className="fixed z-[65] w-52 rounded-lg border border-ink-100 bg-white p-1 shadow-xl" onClick={(e) => e.stopPropagation()}>
          {items.map((a) => (
            <button key={a.label} type="button" role="menuitem" disabled={a.disabled}
              onClick={() => { setPos(null); button.current?.focus(); a.onSelect() }}
              className={clsx('flex min-h-10 w-full items-center gap-2.5 rounded-md px-3 text-left text-sm font-medium disabled:opacity-40', a.danger ? 'text-danger hover:bg-danger-bg' : 'text-ink-700 hover:bg-muted')}>
              {a.icon && <a.icon className="h-4 w-4 shrink-0" aria-hidden />}{a.label}
            </button>
          ))}
        </div>,
        document.body,
      )}
    </>
  )
}

/** An identifier with its copy button beside it. The value is copied as the stored string, leading zeros included. */
export function Copyable({ value, label, children }: { value: string | null | undefined; label?: string; children: ReactNode }) {
  if (!value) return <>{children}</>
  return <span className="inline-flex max-w-full items-center gap-1 align-middle"><span className="min-w-0">{children}</span><CopyButton value={value} label={label} /></span>
}
