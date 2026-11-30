import clsx from 'clsx'
import { useEffect, useState } from 'react'
import {
  ArrowLeft, ArrowUpRight, CalendarDays, ChevronDown, CornerDownRight, Layers, LayoutDashboard, LayoutGrid, LogOut, Menu,
  Package as PackageIcon, ShoppingCart, Star, Wallet, Database, X, type LucideIcon,
} from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { PeriodPicker } from './ui'
import { RELATED, canOpen, moduleById, moduleOfPath, navItemOf, navOf } from '../lib/apps'
import { session } from '../lib/api'
import { CATEGORIES, categoryOf, usePinned, useRecent } from '../lib/hub'
import { useTabApp } from '../lib/tab'
import wordmark from '../assets/comsflow-wordmark.png'

const CAT_ICON: Record<string, LucideIcon> = { warehouse: PackageIcon, sales: ShoppingCart, finance: Wallet, admin: Database }
const HEADING = 'px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-300'
/** One look for every sidebar row: quiet by default, orange tint plus a left marker on the current place. */
const ROW = 'relative flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] font-medium transition'
const ROW_ON = 'bg-brand-50 font-semibold text-brand-700 before:absolute before:inset-y-2 before:left-0 before:w-[3px] before:rounded-full before:bg-brand-500'
const ROW_OFF = 'text-ink-700 hover:bg-ink-50 hover:text-ink-900'

export default function Layout() {
  const { me, workspace, logout, selectWorkspace } = useAuth()
  const loc = useLocation()
  const { app, page, linked, back } = useTabApp()
  const { pinned } = usePinned()
  const { touch } = useRecent()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [toggled, setToggled] = useState<Record<string, boolean>>({})

  const appModule = moduleById(app)
  const pageModule = moduleById(page)
  const nav = navOf(app)
  const current = navItemOf(loc.pathname)
  const backPath = back.split('?')[0]
  /** In a linked page, the sidebar keeps highlighting the function the user came from. */
  const originItem = linked ? navItemOf(backPath) : current
  const view = new URLSearchParams(loc.search).get('view') ?? ''
  const onHome = loc.pathname === '/'
  const close = () => setMobileOpen(false)
  const initial = (me?.full_name || me?.email || '?').trim().charAt(0).toUpperCase()

  // Each module lives in its own tab, so the tab title has to say which one it is.
  useEffect(() => {
    const parts = pageModule ? [current?.label, pageModule.short] : []
    document.title = [...parts, 'COMS-FLOW'].filter(Boolean).join(' · ')
  }, [pageModule, current?.label])

  const wsLink = (to: string, label: string, Icon: LucideIcon, on: boolean, count?: number) => (
    <Link to={to} onClick={close} className={clsx('my-0.5', ROW, on ? ROW_ON : ROW_OFF)}>
      <Icon className={clsx('h-[17px] w-[17px] shrink-0', on ? 'text-brand-500' : 'text-ink-300')} />{label}
      {count !== undefined && <span className={clsx('ml-auto min-w-5 rounded-md px-1.5 text-center text-[11px] font-medium', on ? 'bg-brand-100 text-brand-700' : 'bg-ink-100 text-ink-500')}>{count}</span>}
    </Link>
  )

  /** Sidebar of the launcher tab: categories → modules, every module opens in a new tab. */
  const portalNav = (
    <>
      <div className={clsx(HEADING, 'pt-1')}>Không gian làm việc</div>
      {wsLink('/', 'Tổng quan', LayoutDashboard, onHome && !view)}
      {wsLink('/?view=all', 'Tất cả ứng dụng', Layers, onHome && view === 'all')}
      {wsLink('/?view=pinned', 'Đã ghim', Star, onHome && view === 'pinned', pinned.length)}

      <div className={clsx(HEADING, 'pt-5')}>Danh mục</div>
      {CATEGORIES.map((c) => {
        const Icon = CAT_ICON[c.id] ?? Layers
        const open = toggled[c.id] ?? false
        return (
          <div key={c.id}>
            <button type="button" onClick={() => setToggled((t) => ({ ...t, [c.id]: !open }))} aria-expanded={open}
              className={clsx('my-0.5 w-full text-left', ROW, ROW_OFF)}>
              <Icon className="h-[17px] w-[17px] shrink-0 text-ink-300" />{c.label}
              <span className="ml-auto flex items-center gap-1.5">
                <span className="min-w-5 rounded-md bg-ink-100 px-1.5 text-center text-[11px] text-ink-500">{c.modules.length}</span>
                <ChevronDown className={clsx('h-3.5 w-3.5 text-ink-300 transition', open && 'rotate-180')} />
              </span>
            </button>
            {open && (
              <div className="mb-1 ml-[22px] border-l border-ink-100 pl-2">
                {c.modules.map((mid) => {
                  const m = moduleById(mid)
                  if (!m) return null
                  const MIcon = m.icon
                  if (!canOpen(m.id, workspace)) return <div key={mid} className="my-0.5 flex cursor-not-allowed items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] text-ink-300" title="Cần quyền cao hơn"><MIcon className="h-4 w-4" /><span className="flex-1 truncate">{m.label}</span><span className="rounded bg-ink-50 px-1 text-[9px]">Hạn chế</span></div>
                  return (
                    <a key={mid} href={m.to} target="_blank" rel="noopener" onClick={() => { session.workspace = workspace?.id ?? null; touch(mid); close() }}
                      className="group my-0.5 flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] font-medium text-ink-700 transition hover:bg-ink-50 hover:text-ink-900">
                      <MIcon className="h-4 w-4 shrink-0" /><span className="flex-1 truncate">{m.label}</span>
                      <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-ink-300 group-hover:text-brand-500" aria-label="mở ở tab mới" />
                    </a>
                  )
                })}
              </div>
            )}
          </div>
        )
      })}
    </>
  )

  /** Sidebar of a module tab: only that module's functions, with related functions of other modules attached to them. */
  const appNav = appModule && (
    <>
      <Link to={linked ? back : '/'} onClick={close}
        className={clsx('mb-3 flex items-center gap-2.5 rounded-lg border px-3 py-2 shadow-sm transition', linked ? 'border-brand-500 bg-brand-500 text-white hover:bg-brand-600' : 'border-ink-200 bg-white text-ink-700 hover:bg-ink-50 hover:text-ink-900')}>
        <ArrowLeft className="h-4 w-4 shrink-0" />
        <span className="min-w-0 leading-tight">
          <span className="block truncate text-[12.5px] font-semibold">{linked ? `Quay lại ${originItem?.label ?? appModule.short}` : 'Tất cả phân hệ'}</span>
          {linked && <span className="block truncate text-[10.5px] opacity-90">{appModule.label}</span>}
        </span>
      </Link>

      <div className="mb-3 flex items-center gap-2.5 rounded-lg border border-ink-100 bg-ink-50 px-2.5 py-2.5">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg" style={{ background: categoryOf(app)?.bg, color: categoryOf(app)?.tone }}><appModule.icon className="h-[18px] w-[18px]" /></span>
        <div className="min-w-0">
          <div className="text-[11px] font-medium text-ink-500">{categoryOf(app)?.label}</div>
          <div className="text-[13px] font-semibold leading-snug text-ink-900">{appModule.label}</div>
        </div>
      </div>

      {!nav[0]?.group && <div className={HEADING}>Chức năng</div>}
      {nav.map((n, i) => {
        const SIcon = n.icon
        const isOrigin = originItem?.to === n.to
        const on = !linked && isOrigin
        const related = (RELATED[n.to] ?? []).filter((to) => moduleOfPath(to) !== app && canOpen(moduleOfPath(to), workspace))
        const visiting = linked && isOrigin
        if (visiting && !related.includes(loc.pathname)) related.push(loc.pathname)
        return (
          <div key={n.to}>
            {n.group && n.group !== nav[i - 1]?.group && <div className={clsx(HEADING, i > 0 && 'pt-4')}>{n.group}</div>}
            <Link to={n.to} onClick={close} aria-current={on ? 'page' : undefined}
              className={clsx('my-0.5', ROW, on ? ROW_ON : visiting ? 'bg-ink-50 text-ink-900' : ROW_OFF)}>
              <SIcon className={clsx('h-[17px] w-[17px] shrink-0', on ? 'text-brand-500' : 'text-ink-300')} /><span className="truncate">{n.label}</span>
            </Link>
            {(on || visiting) && related.length > 0 && (
              <div className="mb-1.5 ml-[20px] border-l border-ink-200 pl-2" aria-label={`Liên kết từ ${n.label}`}>
                {related.map((to) => {
                  const target = navItemOf(to)
                  const here = linked && loc.pathname === to
                  return (
                    <Link key={to} to={to} onClick={close} aria-current={here ? 'page' : undefined}
                      className={clsx('my-px flex items-start gap-2 rounded-md px-2 py-1.5 text-[12px] leading-snug transition', here ? 'bg-brand-50 font-semibold text-brand-700' : 'font-medium text-ink-500 hover:bg-ink-50 hover:text-ink-900')}>
                      <CornerDownRight className="mt-0.5 h-3.5 w-3.5 shrink-0 opacity-70" />
                      <span className="min-w-0">{target?.label ?? to}<span className="block text-[10px] opacity-70">{moduleById(moduleOfPath(to))?.short}</span></span>
                    </Link>
                  )
                })}
              </div>
            )}
          </div>
        )
      })}
      {linked && !originItem && current && (
        <div className="mt-3 rounded-xl border border-dashed border-brand-200 px-3 py-2 text-[12px] text-ink-700">Đang xem liên kết: <b>{current.label}</b> ({pageModule?.short})</div>
      )}
    </>
  )

  const sidebar = (
    <aside className={clsx('fixed inset-y-0 left-0 z-50 flex w-[248px] shrink-0 flex-col border-r border-ink-100 bg-white transition-transform md:static md:z-auto md:translate-x-0', mobileOpen ? 'translate-x-0 shadow-xl' : '-translate-x-[110%]')} aria-label="Điều hướng chính">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-ink-100 px-5">
        <Link to="/" onClick={close} className="block min-w-0">
          <img src={wordmark} alt="COMS-FLOW" className="h-9 w-auto max-w-full object-contain object-left" />
        </Link>
        <button className="rounded-lg p-1.5 text-ink-500 hover:bg-ink-50 md:hidden" onClick={close} aria-label="Đóng menu"><X className="h-5 w-5" /></button>
      </div>
      <nav className="scroll-thin flex-1 overflow-y-auto px-3 py-3">{appNav || portalNav}</nav>
      <div className="flex items-center gap-2.5 border-t border-ink-100 px-4 py-3">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-brand-100 text-[13px] font-semibold text-brand-700">{initial}</span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-semibold text-ink-900">{me?.full_name || me?.email}</div>
          <div className="truncate text-[11px] text-ink-500">{workspace ? `${workspace.name} · ${workspace.role}` : 'Chưa có workspace'}</div>
        </div>
        <button onClick={logout} title="Đăng xuất (áp dụng cho mọi tab)" aria-label="Đăng xuất" className="rounded-lg p-1.5 text-ink-500 hover:bg-ink-100 hover:text-ink-900"><LogOut className="h-4 w-4" /></button>
      </div>
    </aside>
  )

  return (
    <div className="flex h-full">
      {sidebar}
      {mobileOpen && <div className="fixed inset-0 z-40 bg-ink-900/45 md:hidden" onClick={close} aria-hidden />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-ink-100 bg-white px-4 py-2 md:px-6">
          <div className="flex min-w-0 items-center gap-3 md:flex-1 md:basis-40">
            <button className="grid h-9 w-9 place-items-center rounded-lg border border-ink-200 bg-white text-ink-700 md:hidden" onClick={() => setMobileOpen(true)} aria-label="Mở menu"><Menu className="h-[18px] w-[18px]" /></button>
            <img src={wordmark} alt="COMS-FLOW" className="h-7 w-auto md:hidden" />
            <div className="hidden min-w-0 items-center gap-2 text-[13px] text-ink-500 md:flex">
              {!pageModule && <LayoutGrid className="h-4 w-4 shrink-0" />}
              <span className="workspace-text hidden truncate xl:inline">{workspace?.name ?? 'Workspace'}</span><span className="hidden text-ink-200 xl:inline">/</span><b className="truncate font-semibold text-ink-900">{pageModule?.label ?? 'Tổng quan'}</b>
              {linked && <span className="shrink-0 rounded-md bg-brand-50 px-2 py-0.5 text-[11px] font-semibold text-brand-700 ring-1 ring-inset ring-brand-200">Liên kết từ {appModule?.short}</span>}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            {page && page !== 'master' && <PeriodPicker />}
            {!page && <span className="hidden items-center gap-1.5 text-xs text-ink-500 lg:flex"><CalendarDays className="h-4 w-4" />{new Date().toLocaleDateString('vi-VN', { weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' })}</span>}
            {me && me.workspaces.length > 1 && (
              <select className="!h-8 !w-auto !py-0 !text-xs" value={workspace?.id ?? ''} onChange={(e) => selectWorkspace(e.target.value)} aria-label="Workspace (chỉ đổi ở tab này)">
                {me.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            )}
          </div>
        </header>
        {appModule && (
          <nav className="flex gap-1 overflow-x-auto border-b border-ink-100 bg-white px-2 py-1.5 md:hidden">
            {linked && <Link to={back} className="flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md bg-brand-500 px-2.5 py-1 text-xs font-semibold text-white"><ArrowLeft className="h-3.5 w-3.5" />Quay lại {appModule.short}</Link>}
            {nav.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => clsx('whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium', isActive ? 'bg-brand-50 font-semibold text-brand-700' : 'text-ink-700')}>{n.label}</NavLink>
            ))}
          </nav>
        )}
        <main className="flex-1 overflow-y-auto p-4 sm:p-6"><div className="mx-auto max-w-[1360px]"><Outlet /></div></main>
      </div>
    </div>
  )
}
