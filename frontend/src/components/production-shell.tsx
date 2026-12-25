// The frame of the production workspace: white sidebar (collapsible) with the daily functions, the settings pages gathered
// behind "Cài đặt", a top bar with search / notifications / account, and a bottom bar on phones.
import clsx from 'clsx'
import { ClipboardCheck, ClipboardList, LayoutDashboard, LayoutGrid, Menu, PackageCheck, PanelLeftClose, PanelLeftOpen, Plus, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import mark from '../assets/comsflow-mark.png'
import { useAuth } from '../context/AuthContext'
import { MODULE_NAV, type NavItem } from '../lib/modules'
import { useTabApp } from '../lib/tab'
import { usePermissions } from './production-parts'
import { AccountMenu } from './shell/AccountMenu'
import { CommandSearch } from './shell/CommandSearch'
import { Notifications } from './shell/Notifications'
import { useTabListKeys } from './shell/AppShell'
import { buttonClass, useDialogFocus } from './ui'

const NAV = MODULE_NAV.production
const NEW = '/production/orders/new'
const SETTINGS = '/production/settings'
const SIDEBAR = NAV.filter((n) => !n.setting && n.to !== NEW && n.to !== SETTINGS)
const SETTINGS_ITEM = NAV.find((n) => n.to === SETTINGS)!
const PHONE: [string, string, typeof Menu][] = [['/production', 'Tổng quan', LayoutDashboard], ['/production/orders', 'Lệnh', ClipboardList], ['/production/receiving', 'Nhận hàng', PackageCheck], ['/production/qc', 'QC', ClipboardCheck]]
const MINI_KEY = 'comsflow.prd.mini'

const readMini = () => { try { return localStorage.getItem(MINI_KEY) === '1' } catch { return false } }

export default function ProductionShell() {
  const { workspace } = useAuth()
  const { pathname } = useLocation()
  const perms = usePermissions()
  const [menu, setMenu] = useState(false)
  const [mini, setMini] = useState(readMini)
  const main = useRef<HTMLElement>(null)
  const sheet = useRef<HTMLDivElement>(null)
  useTabApp() // keeps the "one module per tab" bookkeeping of the main shell
  useDialogFocus(menu, sheet, () => setMenu(false))
  useTabListKeys()
  const here = NAV.find((n) => n.to === pathname || n.also?.includes(pathname)) ?? NAV.filter((n) => !n.end && pathname.startsWith(`${n.to}/`)).sort((a, b) => b.to.length - a.to.length)[0]
  // which sidebar entry stays lit: setting pages belong to "Cài đặt", the new-order page to "Lệnh sản xuất"
  const current = here?.setting ? SETTINGS : here?.to === NEW ? '/production/orders' : here?.to
  useEffect(() => { document.title = [here?.label, 'Quản lý sản xuất', 'COMS-FLOW'].filter(Boolean).join(' · ') }, [here?.label])
  useEffect(() => { main.current?.scrollTo({ top: 0 }); setMenu(false) }, [pathname])
  useEffect(() => { document.body.classList.add('prd-ui'); return () => document.body.classList.remove('prd-ui') }, []) // dialogs and dropdowns render outside the shell
  const collapse = () => setMini((v) => { try { localStorage.setItem(MINI_KEY, v ? '0' : '1') } catch { /* storage blocked */ } return !v })

  const sidebar = (small: boolean, drawer: boolean) => {
    const item = (n: NavItem) => {
      const I = n.icon
      const on = current === n.to
      return (
        <Link key={n.to} to={n.to} aria-current={on ? 'page' : undefined} title={small ? n.label : undefined} aria-label={small ? n.label : undefined}
          className={clsx('flex min-h-[42px] items-center gap-3 rounded-[9px] text-[14.5px] transition', small ? 'justify-center' : 'px-3',
            on ? 'bg-brand-50 font-semibold text-brand-800' : 'font-medium text-ink-700 hover:bg-ink-50 hover:text-ink-900')}>
          <I className={clsx('h-[18px] w-[18px] shrink-0', on && 'text-brand-500')} strokeWidth={1.8} aria-hidden />{!small && <span className="min-w-0 flex-1 truncate">{n.label}</span>}
        </Link>
      )
    }
    const foot = clsx('flex min-h-[38px] w-full items-center gap-3 rounded-[9px] text-[13.5px] text-ink-500 transition hover:bg-ink-50 hover:text-ink-900', small ? 'justify-center' : 'px-3 text-left')
    return (
      <aside className={clsx('flex h-full shrink-0 flex-col border-r border-ink-100 bg-white px-3 py-3.5', small ? 'w-[76px]' : 'w-[248px]')} aria-label="Điều hướng Quản lý sản xuất">
        <Link to="/production" className={clsx('mb-4 flex items-center gap-2.5', small ? 'justify-center' : 'px-2')} aria-label="COMS-FLOW, về tổng quan sản xuất">
          <img src={mark} alt="" className="h-9 w-9 shrink-0 object-contain" />
          {!small && <span className="min-w-0 leading-tight"><b className="block text-base font-bold text-ink-900">COMS-FLOW</b><small className="block truncate text-[12.5px] text-ink-500">{workspace?.name ?? 'Sản xuất'}</small></span>}
        </Link>
        {perms.order && (
          <Link to={NEW} className={clsx(buttonClass('primary'), 'mb-3.5 !text-white', small && '!px-0')} title={small ? 'Tạo lệnh sản xuất' : undefined} aria-label={small ? 'Tạo lệnh sản xuất' : undefined}>
            <Plus className="h-[18px] w-[18px]" aria-hidden />{!small && 'Tạo lệnh sản xuất'}
          </Link>
        )}
        <nav aria-label="Điều hướng chính" className="scroll-thin flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto">
          {SIDEBAR.map(item)}
          <hr className="mx-2 my-2.5 border-ink-100" />
          {item(SETTINGS_ITEM)}
        </nav>
        <div className="flex flex-col gap-0.5 border-t border-ink-100 pt-2.5">
          <Link to="/" className={foot} title={small ? 'Phân hệ khác' : undefined} aria-label={small ? 'Phân hệ khác' : undefined}><LayoutGrid className="h-[18px] w-[18px]" aria-hidden />{!small && 'Phân hệ khác'}</Link>
          {!drawer && <button type="button" className={foot} onClick={collapse} aria-pressed={small} title={small ? 'Mở rộng menu' : undefined} aria-label={small ? 'Mở rộng menu' : undefined}>
            {small ? <PanelLeftOpen className="h-[18px] w-[18px]" aria-hidden /> : <PanelLeftClose className="h-[18px] w-[18px]" aria-hidden />}{!small && 'Thu gọn menu'}</button>}
        </div>
      </aside>
    )
  }

  return (
    <div className="prd flex h-full bg-ink-50 text-ink-900">
      <a href="#content" className="sr-only z-[90] rounded-lg bg-white px-4 py-2 font-semibold text-brand-700 shadow-md focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Bỏ qua menu, tới nội dung</a>
      <div className="hidden lg:block">{sidebar(mini, false)}</div>
      {menu && (
        <div ref={sheet} tabIndex={-1} className="fixed inset-0 z-40 outline-none lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="absolute inset-0 bg-ink-900/45" onClick={() => setMenu(false)} aria-hidden />
          <div className="relative h-full w-[248px]">{sidebar(false, true)}<button type="button" onClick={() => setMenu(false)} aria-label="Đóng menu" className="absolute right-[-48px] top-3 grid h-11 w-11 place-items-center rounded-lg bg-white"><X className="h-5 w-5" /></button></div>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-[60px] shrink-0 items-center gap-3 border-b border-ink-100 bg-white px-3.5 md:px-6 xl:px-7">
          <nav aria-label="Vị trí hiện tại" className="min-w-0 flex-1"><ol className="flex min-w-0 items-center gap-2.5 text-[13.5px]">
            <li className="hidden text-ink-500 sm:block">Sản xuất</li><li className="hidden text-ink-300 sm:block" aria-hidden>/</li>
            {here?.setting && <><li><Link to={SETTINGS} className="text-ink-500 hover:text-ink-900 hover:underline">Cài đặt</Link></li><li className="text-ink-300" aria-hidden>/</li></>}
            <li className="min-w-0 truncate font-semibold" aria-current="page">{here?.label ?? 'Sản xuất'}</li></ol></nav>
          <div className="flex shrink-0 items-center gap-1 md:gap-2"><CommandSearch /><Notifications /><AccountMenu /></div>
        </header>
        <main ref={main} id="content" tabIndex={-1} className="flex-1 overflow-y-auto p-3.5 outline-none md:p-6 xl:px-7"><div key={workspace?.id ?? ''} className="mx-auto w-full max-w-[1600px]"><Outlet /></div></main>
        <nav aria-label="Chuyển nhanh" className="grid shrink-0 grid-cols-5 border-t border-ink-100 bg-white p-1 pb-[calc(0.25rem+env(safe-area-inset-bottom))] lg:hidden">
          {PHONE.map(([to, label, I]) => {
            const on = current === to
            return <Link key={to} to={to} aria-current={on ? 'page' : undefined} className={clsx('flex min-h-[52px] flex-col items-center justify-center gap-0.5 rounded-[9px] text-[11.5px]', on ? 'bg-brand-50 font-bold text-brand-800' : 'font-medium text-ink-500')}><I className="h-[21px] w-[21px]" strokeWidth={1.8} aria-hidden />{label}</Link>
          })}
          <button type="button" onClick={() => setMenu(true)} aria-haspopup="dialog" aria-expanded={menu} className="flex min-h-[52px] flex-col items-center justify-center gap-0.5 rounded-[9px] text-[11.5px] font-medium text-ink-500"><Menu className="h-[21px] w-[21px]" strokeWidth={1.8} aria-hidden />Thêm</button>
        </nav>
      </div>
    </div>
  )
}
