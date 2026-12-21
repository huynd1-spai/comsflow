// The frame of the production workspace, following the team's reference app: graphite 250px sidebar with the brand orange on the
// current item, a white top bar with the breadcrumb, and the shared search / notifications / account menu of the ERP.
import clsx from 'clsx'
import { ArrowLeft, Menu, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import mark from '../assets/comsflow-mark.png'
import { useAuth } from '../context/AuthContext'
import { MODULE_NAV } from '../lib/modules'
import { useTabApp } from '../lib/tab'
import { AccountMenu } from './shell/AccountMenu'
import { CommandSearch } from './shell/CommandSearch'
import { Notifications } from './shell/Notifications'

const NAV = MODULE_NAV.production

export default function ProductionShell() {
  const { workspace } = useAuth()
  const { pathname } = useLocation()
  const [menu, setMenu] = useState(false)
  const main = useRef<HTMLElement>(null)
  useTabApp() // keeps the "one module per tab" bookkeeping of the main shell
  const here = NAV.find((n) => n.to === pathname || n.also?.includes(pathname)) ?? NAV.filter((n) => !n.end && pathname.startsWith(`${n.to}/`)).sort((a, b) => b.to.length - a.to.length)[0]
  useEffect(() => { document.title = [here?.label, 'Quản lý sản xuất', 'COMS-FLOW'].filter(Boolean).join(' · ') }, [here?.label])
  useEffect(() => { main.current?.scrollTo({ top: 0 }); setMenu(false) }, [pathname])
  useEffect(() => { document.body.classList.add('prd-ui'); return () => document.body.classList.remove('prd-ui') }, []) // dialogs and tooltips render outside the shell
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

  const sidebar = (
    <aside className="flex h-full w-[250px] shrink-0 flex-col bg-[#17181c] px-3.5 pb-5 pt-6 text-white" aria-label="Điều hướng Quản lý sản xuất">
      <Link to="/production" className="mx-2 mb-7 flex items-center gap-3 text-white" aria-label="COMS-FLOW, về báo cáo tổng quan">
        <img src={mark} alt="" className="h-10 w-10 shrink-0 rounded-lg bg-white/95 object-contain p-1" />
        <span className="min-w-0 leading-tight"><b className="block text-[19px] font-extrabold tracking-wide">COMSFLOW</b><small className="block text-[9px] font-semibold uppercase tracking-[0.16em] text-[#a3a7b0]">Quản lý sản xuất</small></span>
      </Link>
      <nav aria-label="Điều hướng chính" className="scroll-thin min-h-0 flex-1 overflow-y-auto pr-1">
        {groups.map((g, gi) => (
          <div key={g.label || gi} className="mb-3">
            {g.label && <div className="mx-3 mb-1.5 mt-3 text-[10.5px] font-semibold uppercase tracking-[0.1em] text-[#7d828d]">{g.label}</div>}
            {g.items.map((n) => {
              const I = n.icon
              const on = here?.to === n.to
              return (
                <Link key={n.to} to={n.to} aria-current={on ? 'page' : undefined}
                  className={clsx('relative my-0.5 flex min-h-[42px] items-center gap-3 rounded-[10px] px-3.5 py-2 text-[13.5px] font-medium leading-snug transition',
                    on ? 'bg-[#ee741f]/[0.16] font-semibold text-white before:absolute before:-left-3.5 before:top-2 before:bottom-2 before:w-[3px] before:rounded-r before:bg-[#ee741f]' : 'text-[#b4b8c1] hover:bg-white/[0.06] hover:text-white')}>
                  <I className={clsx('h-[18px] w-[18px] shrink-0', on && 'text-[#ff9a4d]')} strokeWidth={1.75} aria-hidden /><span className="min-w-0 flex-1">{n.label}</span>
                </Link>
              )
            })}
          </div>
        ))}
      </nav>
      <div className="mt-3 border-t border-[#383a41] px-1 pt-4 text-[12px] text-[#b9bdc4]">
        <Link to="/" className="mb-3 flex items-center gap-2 rounded-lg px-2 py-2 font-medium text-[#c9ccd3] hover:bg-[#2e3035] hover:text-white"><ArrowLeft className="h-4 w-4" aria-hidden />Tất cả phân hệ ERP</Link>
        <div className="px-2"><span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full bg-[#7cbda1]" aria-hidden />Dữ liệu dùng chung<small className="mt-1 block truncate text-[11px] text-[#8e939d]">{workspace?.name ?? ''}</small></div>
      </div>
    </aside>
  )

  return (
    <div className="prd flex h-full bg-[#f5f6f8] text-[#202124]">
      <a href="#content" className="sr-only z-[90] rounded-lg bg-white px-4 py-2 font-semibold text-brand-700 shadow-md focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Bỏ qua menu, tới nội dung</a>
      <div className="hidden lg:block">{sidebar}</div>
      {menu && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="absolute inset-0 bg-[#14151a]/55" onClick={() => setMenu(false)} aria-hidden />
          <div className="relative h-full w-[250px]">{sidebar}<button type="button" onClick={() => setMenu(false)} aria-label="Đóng menu" className="absolute right-[-44px] top-3 grid h-9 w-9 place-items-center rounded-lg bg-white"><X className="h-4 w-4" /></button></div>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center gap-3 border-b border-[#e8e9ee] bg-white/95 backdrop-blur px-4 md:px-6 xl:px-8">
          <button type="button" aria-label="Mở menu" onClick={() => setMenu(true)} className="grid h-10 w-10 shrink-0 place-items-center rounded-lg border border-[#dedfe3] text-[#202124] lg:hidden"><Menu className="h-5 w-5" /></button>
          <nav aria-label="Vị trí hiện tại" className="min-w-0 flex-1"><ol className="flex min-w-0 items-center gap-3 text-[13px]">
            <li className="hidden text-[#667085] sm:block">Quản lý sản xuất</li><li className="hidden text-[#9aa0aa] sm:block" aria-hidden>/</li>
            <li className="min-w-0 truncate font-semibold text-[#202124]" aria-current="page">{here?.label ?? 'Sản xuất'}</li></ol></nav>
          <div className="flex shrink-0 items-center gap-1 md:gap-2"><CommandSearch /><Notifications /><AccountMenu /></div>
        </header>
        <main ref={main} id="content" tabIndex={-1} className="flex-1 overflow-y-auto p-4 outline-none md:p-6 xl:px-8 xl:py-8"><div key={workspace?.id ?? ''} className="mx-auto w-full max-w-[1700px]"><Outlet /></div></main>
      </div>
    </div>
  )
}
