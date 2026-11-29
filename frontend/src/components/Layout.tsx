import clsx from 'clsx'
import { useEffect, useState } from 'react'
import {
  ArrowLeft, ArrowUpRight, CalendarDays, ChevronDown, CornerDownRight, Layers, LayoutDashboard, LayoutGrid, Lightbulb, LogOut, Menu,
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
import mark from '../assets/comsflow-mark.png'

const CAT_ICON: Record<string, LucideIcon> = { warehouse: PackageIcon, sales: ShoppingCart, finance: Wallet, admin: Database }
const HEADING = 'px-3 pb-2 text-[10px] font-bold uppercase tracking-[0.13em] text-ink-300'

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
    <Link to={to} onClick={close} className={clsx('my-0.5 flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-semibold transition', on ? 'bg-brand-50 text-[#c45b09] shadow-[inset_3px_0_var(--color-brand-500)]' : 'text-[#727272] hover:bg-brand-50 hover:text-[#bc5105]')}>
      <Icon className={clsx('h-[18px] w-[18px] shrink-0', on && 'text-brand-500')} />{label}
      {count !== undefined && <span className={clsx('ml-auto min-w-6 rounded-lg px-1.5 py-0.5 text-center text-[11px]', on ? 'bg-brand-100 text-[#b15007]' : 'bg-[#f4f2ef] text-[#8e8580]')}>{count}</span>}
    </Link>
  )

  /** Sidebar of the launcher tab: categories → modules, every module opens in a new tab. */
  const portalNav = (
    <>
      <div className={clsx(HEADING, 'pt-1')}>Không gian làm việc</div>
      {wsLink('/', 'Tổng quan', LayoutDashboard, onHome && !view)}
      {wsLink('/?view=all', 'Tất cả ứng dụng', Layers, onHome && view === 'all')}
      {wsLink('/?view=pinned', 'Đã ghim', Star, onHome && view === 'pinned', pinned.length)}

      <div className={clsx(HEADING, 'pt-6')}>Danh mục</div>
      {CATEGORIES.map((c) => {
        const Icon = CAT_ICON[c.id] ?? Layers
        const open = toggled[c.id] ?? false
        return (
          <div key={c.id}>
            <button type="button" onClick={() => setToggled((t) => ({ ...t, [c.id]: !open }))} aria-expanded={open}
              className="my-0.5 flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] font-semibold text-[#727272] transition hover:bg-brand-50 hover:text-[#bc5105]">
              <Icon className="h-[18px] w-[18px] shrink-0" />{c.label}
              <span className="ml-auto flex items-center gap-1.5">
                <span className="min-w-6 rounded-lg bg-[#f4f2ef] px-1.5 py-0.5 text-center text-[11px] text-[#8e8580]">{c.modules.length}</span>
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
                      className="group my-0.5 flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] font-semibold text-[#6b6b6b] transition hover:bg-brand-50 hover:text-[#bc5105]">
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
        className={clsx('mb-3 flex items-center gap-2.5 rounded-xl border px-3 py-2.5 transition', linked ? 'border-brand-500 bg-brand-500 text-white shadow-[0_8px_18px_rgba(235,105,11,0.25)] hover:bg-brand-600' : 'border-ink-100 bg-white text-ink-700 hover:border-[#f0bf9a] hover:bg-brand-50 hover:text-[#bc5105]')}>
        <ArrowLeft className="h-4 w-4 shrink-0" />
        <span className="min-w-0 leading-tight">
          <span className="block truncate text-[12.5px] font-bold">{linked ? `Quay lại ${originItem?.label ?? appModule.short}` : 'Tất cả phân hệ'}</span>
          {linked && <span className="block truncate text-[10.5px] opacity-90">{appModule.label}</span>}
        </span>
      </Link>

      <div className="mb-3 flex items-center gap-3 rounded-2xl bg-ink-50 px-3 py-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl" style={{ background: categoryOf(app)?.bg, color: categoryOf(app)?.tone }}><appModule.icon className="h-5 w-5" /></span>
        <div className="min-w-0">
          <div className="text-[9.5px] font-bold uppercase tracking-[0.12em] text-ink-300">{categoryOf(app)?.label}</div>
          <div className="text-[13px] font-extrabold leading-snug text-ink-900">{appModule.label}</div>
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
              className={clsx('my-0.5 flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-semibold transition', on ? 'bg-brand-500 text-white' : visiting ? 'bg-brand-50 text-[#c45b09]' : 'text-[#6b6b6b] hover:bg-brand-50 hover:text-[#bc5105]')}>
              <SIcon className="h-[17px] w-[17px] shrink-0" /><span className="truncate">{n.label}</span>
            </Link>
            {(on || visiting) && related.length > 0 && (
              <div className="mb-1.5 ml-[21px] border-l border-brand-100 pl-2" aria-label={`Liên kết từ ${n.label}`}>
                {related.map((to) => {
                  const target = navItemOf(to)
                  const here = linked && loc.pathname === to
                  return (
                    <Link key={to} to={to} onClick={close} aria-current={here ? 'page' : undefined}
                      className={clsx('my-px flex items-start gap-2 rounded-md px-2 py-1.5 text-[12px] leading-snug transition', here ? 'bg-brand-500 font-semibold text-white' : 'font-medium text-[#777] hover:bg-brand-50 hover:text-[#bc5105]')}>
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
    <aside className={clsx('fixed inset-y-0 left-0 z-50 flex w-[262px] flex-col border-r border-ink-100 bg-white px-4 pb-4 pt-6 shadow-[4px_0_20px_rgba(42,36,30,0.025)] transition-transform md:static md:z-auto md:translate-x-0 md:shadow-none', mobileOpen ? 'translate-x-0' : '-translate-x-[110%]')} aria-label="Điều hướng chính">
      <div className="flex items-start justify-between px-2 pb-5">
        <Link to="/" onClick={close} className="block min-w-0">
          <img src={wordmark} alt="COMS-FLOW" className="h-auto w-[190px] max-w-full object-contain object-left" />
          <span className="ml-0.5 mt-1.5 block text-[9px] font-bold uppercase tracking-[0.18em] text-[#99908c]">ERP · Workspace</span>
        </Link>
        <button className="rounded-lg p-1.5 text-ink-500 hover:bg-ink-50 md:hidden" onClick={close} aria-label="Đóng menu"><X className="h-5 w-5" /></button>
      </div>
      <nav className="scroll-thin -mr-2 flex-1 overflow-y-auto pr-2">{appNav || portalNav}</nav>
      {onHome && (
        <div className="my-3 rounded-2xl border border-[#f8e4d4] bg-gradient-to-br from-[#fff5eb] to-[#fffbf7] p-3.5">
          <span className="mb-2 grid h-8 w-8 place-items-center rounded-[9px] bg-[#ffe5d0] text-brand-500"><Lightbulb className="h-[18px] w-[18px]" /></span>
          <strong className="mb-1 block text-xs font-bold text-[#5b4c41]">Mỗi phân hệ một tab</strong>
          <p className="text-[11px] leading-relaxed text-[#8a796d]">Chọn phân hệ để mở ở tab mới. Các tab dùng chung đăng nhập và cùng một nguồn dữ liệu.</p>
        </div>
      )}
      <div className="flex items-center gap-2.5 border-t border-ink-100 px-2 pb-0.5 pt-3.5">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[10px] border border-[#ffe4ce] bg-[#fff6ec]"><img src={mark} alt="" className="h-[22px] w-[22px] object-contain" /></span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-bold text-ink-700">{me?.full_name || me?.email}</div>
          <div className="truncate text-[10px] text-[#99918d]">{workspace ? `${workspace.name} · ${workspace.role}` : 'Chưa có workspace'}</div>
        </div>
        <button onClick={logout} title="Đăng xuất (áp dụng cho mọi tab)" aria-label="Đăng xuất" className="rounded-lg p-1.5 text-ink-500 hover:bg-brand-50 hover:text-brand-500"><LogOut className="h-4 w-4" /></button>
      </div>
    </aside>
  )

  return (
    <div className="flex h-full">
      {sidebar}
      {mobileOpen && <div className="fixed inset-0 z-40 bg-[#3a281ba8] md:hidden" onClick={close} aria-hidden />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-ink-100 bg-white/95 px-4 py-2.5 backdrop-blur md:min-h-[68px] md:px-8">
          <div className="flex items-center gap-3">
            <button className="grid h-9 w-9 place-items-center rounded-[11px] border border-ink-100 bg-white text-ink-500 md:hidden" onClick={() => setMobileOpen(true)} aria-label="Mở menu"><Menu className="h-[18px] w-[18px]" /></button>
            <img src={wordmark} alt="COMS-FLOW" className="h-8 w-auto md:hidden" />
            <div className="hidden items-center gap-2.5 text-[13px] font-medium text-[#97a1b5] md:flex">
              {!pageModule && <LayoutGrid className="h-4 w-4" />}
              <span className="workspace-text">{workspace?.name ?? 'Workspace'}</span><span className="text-lg text-[#cbd3e2]">/</span><b className="font-bold text-[#555]">{pageModule?.label ?? 'Tổng quan'}</b>
              {linked && <span className="rounded-full bg-brand-100 px-2 py-0.5 text-[11px] font-bold text-brand-700">Liên kết từ {appModule?.short}</span>}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {page && page !== 'master' && <PeriodPicker />}
            <span className="hidden items-center gap-1.5 text-xs font-semibold text-[#7d889d] lg:flex"><CalendarDays className="h-4 w-4" />{new Date().toLocaleDateString('vi-VN', { weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' })}</span>
            {me && me.workspaces.length > 1 && (
              <select className="!w-auto" value={workspace?.id ?? ''} onChange={(e) => selectWorkspace(e.target.value)} aria-label="Workspace (chỉ đổi ở tab này)">
                {me.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            )}
            <span className="grid h-9 w-9 place-items-center rounded-[11px] border border-[#f6e3d0] bg-[#fff8f1] text-sm font-extrabold text-brand-500" title={me?.email}>{initial}</span>
          </div>
        </header>
        {appModule && (
          <nav className="flex gap-1 overflow-x-auto border-b border-ink-100 bg-white px-2 py-1.5 md:hidden">
            {linked && <Link to={back} className="flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg bg-brand-500 px-2.5 py-1 text-xs font-bold text-white"><ArrowLeft className="h-3.5 w-3.5" />Quay lại {appModule.short}</Link>}
            {nav.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => clsx('whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-semibold', isActive ? 'bg-brand-500 text-white' : 'text-ink-700')}>{n.label}</NavLink>
            ))}
          </nav>
        )}
        <main className="flex-1 overflow-y-auto p-4 sm:p-6 md:px-8"><div className="mx-auto max-w-7xl"><Outlet /></div></main>
      </div>
    </div>
  )
}
