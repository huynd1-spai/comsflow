import clsx from 'clsx'
import { ArrowUpRight, Search } from 'lucide-react'
import { useEffect, useMemo, useState, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { MODULES, canOpen, moduleOfPath, navOf } from '../../lib/apps'
import { session } from '../../lib/api'
import { useTabApp } from '../../lib/tab'
import { Modal, SearchInput } from '../ui'

const plain = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/gi, 'd').toLowerCase()

/** Jump to any function the user may open. Functions of another module open in their own tab. */
export function CommandSearch() {
  const { workspace } = useAuth()
  const { app } = useTabApp()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [at, setAt] = useState(0)

  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setOpen(true) } }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])

  const all = useMemo(() => MODULES.filter((m) => canOpen(m.id, workspace)).flatMap((m) => navOf(m.id).map((n) => ({ ...n, module: m.short }))), [workspace])
  const found = useMemo(() => {
    const words = plain(q).split(/\s+/).filter(Boolean)
    return all.filter((n) => words.every((w) => plain(`${n.label} ${n.module} ${n.group ?? ''}`).includes(w))).slice(0, 12)
  }, [all, q])
  const close = () => { setOpen(false); setQ(''); setAt(0) }
  const newTab = (to: string) => !!app && moduleOfPath(to) !== app
  const go = (to: string) => {
    close()
    if (newTab(to)) { session.workspace = workspace?.id ?? null; window.open(to, '_blank', 'noopener') } else navigate(to)
  }
  const keys = (e: KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setAt((i) => Math.min(found.length - 1, i + 1)) }
    if (e.key === 'ArrowUp') { e.preventDefault(); setAt((i) => Math.max(0, i - 1)) }
    if (e.key === 'Enter' && found[at]) { e.preventDefault(); go(found[at].to) }
  }

  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-label="Tìm chức năng (Ctrl K)"
        className="flex h-10 items-center gap-2 rounded-lg border border-ink-200 bg-white px-3 text-sm text-ink-500 hover:bg-subtle max-md:w-10 max-md:justify-center max-md:px-0 md:w-64">
        <Search className="h-4 w-4 shrink-0" aria-hidden /><span className="flex-1 truncate text-left max-md:hidden">Tìm chức năng…</span>
        <kbd className="rounded border border-ink-100 bg-subtle px-1.5 font-sans text-[11px] max-lg:hidden">⌘K</kbd>
      </button>
      <Modal open={open} title="Tìm chức năng" onClose={close}>
        <div onKeyDown={keys}>
          {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
          <div ref={(el) => { el?.querySelector('input')?.focus() }}><SearchInput value={q} onChange={(v) => { setQ(v); setAt(0) }} label="Tên chức năng hoặc phân hệ" placeholder="VD: đơn sản xuất, đối soát…" /></div>
          <ul className="scroll-thin mt-3 max-h-[50vh] overflow-y-auto" aria-label="Kết quả">
            {found.map((n, i) => (
              <li key={n.to}>
                <button type="button" onClick={() => go(n.to)} onMouseEnter={() => setAt(i)} className={clsx('flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left', i === at ? 'bg-brand-50' : '')}>
                  <n.icon className="h-[18px] w-[18px] shrink-0 text-ink-500" strokeWidth={1.75} aria-hidden />
                  <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink-900">{n.label}</span>
                  <span className="shrink-0 text-xs text-ink-700">{n.module}</span>
                  {newTab(n.to) && <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-ink-300" aria-label="mở ở tab mới" />}
                </button>
              </li>
            ))}
            {!found.length && <li className="px-3 py-6 text-center text-sm text-ink-500">Không có chức năng nào khớp “{q}”.</li>}
          </ul>
        </div>
      </Modal>
    </>
  )
}
