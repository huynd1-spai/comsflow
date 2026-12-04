// The frame of the returns workspace, laid out like the team's V25 app: own brand block, "Không gian làm việc" menu with the
// waiting-parcel count, shared-data note and profile at the bottom, and a slim top bar with breadcrumb, date and connection state.
import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowLeft, LogOut, Menu, PackageOpen, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { get } from '../lib/api'
import { MODULE_NAV } from '../lib/modules'
import { useTabApp } from '../lib/tab'
import { fmtNum } from '../lib/format'
import { ROLE_LABEL, initialOf } from './shell/account'
import { AccountMenu } from './shell/AccountMenu'

const NAV = MODULE_NAV.returns

function useOnline() {
  const [on, setOn] = useState(() => navigator.onLine)
  useEffect(() => {
    const up = () => setOn(true); const down = () => setOn(false)
    window.addEventListener('online', up); window.addEventListener('offline', down)
    return () => { window.removeEventListener('online', up); window.removeEventListener('offline', down) }
  }, [])
  return on
}

export default function ReturnsShell() {
  const { me, workspace, logout } = useAuth()
  const { pathname } = useLocation()
  const online = useOnline()
  const [menu, setMenu] = useState(false)
  const main = useRef<HTMLElement>(null)
  useTabApp() // keeps the "one module per tab" bookkeeping of the main shell
  const waiting = useQuery({ queryKey: ['returns', 'v25-overview'], queryFn: () => get<{ waiting_receipt: number }>('/returns/v25/overview'), retry: false, refetchInterval: 60_000 })
  const here = NAV.find((n) => (n.end ? pathname === n.to : pathname === n.to || pathname.startsWith(`${n.to}/`)))
  useEffect(() => { document.title = [here?.label, 'Hàng hoàn', 'COMS-FLOW'].filter(Boolean).join(' · ') }, [here?.label])
  useEffect(() => { main.current?.scrollTo({ top: 0 }); setMenu(false) }, [pathname])
  useEffect(() => {
    if (!menu) return
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenu(false) }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [menu])

  const groups = NAV.reduce<{ label: string; items: typeof NAV }[]>((acc, n) => {
    const label = n.group ?? ''
    const last = acc[acc.length - 1]
    if (last && last.label === label) last.items.push(n); else acc.push({ label, items: [n] })
    return acc
  }, [])
  const name = me?.full_name || me?.email || 'Tài khoản'

  const sidebar = (
    <aside className="flex h-full w-60 shrink-0 flex-col border-r border-[#e2e8f0] bg-white px-3 pb-4 pt-6" aria-label="Điều hướng Hàng hoàn">
      <Link to="/returns" className="mb-8 flex items-center gap-2.5 px-0.5" aria-label="COMS FLOW, về tổng quan">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[10px] bg-[#ea580c] text-white"><PackageOpen className="h-5 w-5" aria-hidden /></span>
        <span className="min-w-0 leading-tight"><b className="block text-[17px] font-bold tracking-[-0.05em] text-[#0f172a]">COMS FLOW.</b><small className="block text-[8px] font-semibold uppercase tracking-[0.18em] text-[#64748b]">Return operations</small></span>
      </Link>
      <nav aria-label="Điều hướng chính" className="scroll-thin min-h-0 flex-1 overflow-y-auto">
        {groups.map((g) => (
          <div key={g.label} className="mb-2">
            {g.label && <div className="px-3 pb-2 pt-3 text-[9px] font-semibold uppercase tracking-[0.13em] text-[#64748b]">{g.label}</div>}
            {g.items.map((n) => {
              const I = n.icon
              const on = here?.to === n.to
              const count = n.to === '/returns/receiving' ? waiting.data?.waiting_receipt : undefined
              return (
                <Link key={n.to} to={n.to} aria-current={on ? 'page' : undefined}
                  className={clsx('my-0.5 flex min-h-[44px] items-center gap-2.5 rounded-lg px-2.5 py-2.5 text-[13px] font-medium leading-snug transition', on ? 'bg-[#fff1e8] text-[#9a3412]' : 'text-[#334155] hover:bg-[#f1f5f9]')}>
                  <I className={clsx('h-[18px] w-[18px] shrink-0', on ? 'text-[#ea580c]' : 'text-[#64748b]')} strokeWidth={1.75} aria-hidden />
                  <span className="min-w-0 flex-1">{n.label}</span>
                  {!!count && <span className="num rounded-md border border-[#e2e8f0] bg-white px-1.5 text-[11px] font-semibold text-[#475569]">{fmtNum(count)}</span>}
                </Link>
              )
            })}
          </div>
        ))}
      </nav>
      <div className="mt-3 space-y-3">
        <Link to="/" className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-[12px] font-medium text-[#475569] hover:bg-[#f1f5f9]"><ArrowLeft className="h-4 w-4" aria-hidden />Tất cả phân hệ ERP</Link>
        <div className="flex items-start gap-2 rounded-lg border border-[#e2e8f0] px-2.5 py-3">
          <span className={clsx('mt-1 h-2 w-2 shrink-0 rounded-full', online ? 'bg-[#059669]' : 'bg-[#dc2626]')} aria-hidden />
          <span className="min-w-0 text-[11px] leading-snug"><b className="block text-[#0f172a]">{online ? 'ERP đã kết nối' : 'Mất kết nối'}</b><span className="text-[#64748b]">Dữ liệu dùng chung cho đội kho</span></span>
        </div>
        <div className="flex items-center gap-2.5 border-t border-[#e2e8f0] pt-4">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[#ffedd5] text-sm font-bold text-[#9a3412]" aria-hidden>{initialOf(me)}</span>
          <span className="min-w-0 flex-1 text-[12px] leading-tight"><b className="block truncate text-[#0f172a]">{name}</b><span className="block truncate text-[#64748b]">{workspace ? `${ROLE_LABEL[workspace.role] ?? workspace.role} · ${workspace.name}` : ''}</span></span>
          <button type="button" onClick={logout} aria-label="Đăng xuất" className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-[#64748b] hover:bg-[#f1f5f9]"><LogOut className="h-4 w-4" aria-hidden /></button>
        </div>
      </div>
    </aside>
  )

  return (
    <div className="v25 flex h-full bg-[#f8fafc] text-[#0f172a]">
      <a href="#content" className="sr-only z-[90] rounded-lg bg-white px-4 py-2 font-semibold text-brand-700 shadow-md focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Bỏ qua menu, tới nội dung</a>
      <div className="hidden lg:block">{sidebar}</div>
      {menu && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="absolute inset-0 bg-[#0f172a]/45" onClick={() => setMenu(false)} aria-hidden />
          <div className="relative h-full w-60">{sidebar}<button type="button" onClick={() => setMenu(false)} aria-label="Đóng menu" className="absolute right-[-44px] top-3 grid h-9 w-9 place-items-center rounded-lg bg-white"><X className="h-4 w-4" /></button></div>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-[72px] shrink-0 items-center gap-4 border-b border-[#e2e8f0] bg-white px-4 md:px-6 xl:px-10">
          <button type="button" aria-label="Mở menu" onClick={() => setMenu(true)} className="grid h-10 w-10 shrink-0 place-items-center rounded-lg border border-[#e2e8f0] text-[#334155] lg:hidden"><Menu className="h-5 w-5" /></button>
          <nav aria-label="Vị trí hiện tại" className="min-w-0 flex-1"><ol className="flex min-w-0 items-center gap-2 text-[13px]">
            <li className="hidden text-[#64748b] sm:block">Vận hành kho</li><li className="hidden text-[#94a3b8] sm:block" aria-hidden>/</li>
            <li className="min-w-0 truncate font-semibold text-[#0f172a]" aria-current="page">{here?.label ?? 'Hàng hoàn'}</li></ol></nav>
          <span className="hidden text-[13px] text-[#475569] sm:block">{new Date().toLocaleDateString('vi-VN')}</span>
          <span className={clsx('hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-medium sm:inline-flex', online ? 'border-[#a7f3d0] bg-[#ecfdf5] text-[#047857]' : 'border-[#fecaca] bg-[#fef2f2] text-[#b91c1c]')}>
            <span className={clsx('h-1.5 w-1.5 rounded-full', online ? 'bg-[#059669]' : 'bg-[#dc2626]')} aria-hidden />{online ? 'Đang kết nối' : 'Mất kết nối'}
          </span>
          <AccountMenu />
        </header>
        <main ref={main} id="content" tabIndex={-1} className="flex-1 overflow-y-auto p-4 outline-none md:p-6 xl:px-10 xl:py-8"><div key={workspace?.id ?? ''} className="mx-auto w-full max-w-[1800px]"><Outlet /></div></main>
      </div>
    </div>
  )
}
