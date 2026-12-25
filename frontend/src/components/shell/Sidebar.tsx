import clsx from 'clsx'
import { useState } from 'react'
import { ArrowLeft, ArrowUpRight, ChevronDown, CornerDownRight, Database, Layers, LayoutDashboard, LayoutGrid, LogOut, Package, Settings, ShoppingCart, Star, Wallet, X, type LucideIcon } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { RELATED, canOpen, moduleById, moduleOfPath, navItemOf, navOf } from '../../lib/apps'
import { session } from '../../lib/api'
import { CATEGORIES, categoryOf, usePinned, useRecent } from '../../lib/hub'
import { SETTINGS_PATH, useTabApp } from '../../lib/tab'
import { ROLE_LABEL, initialOf } from './account'
import wordmark from '../../assets/comsflow-wordmark.png'

const CAT_ICON: Record<string, LucideIcon> = { warehouse: Package, sales: ShoppingCart, finance: Wallet, admin: Database }
const HEADING = 'px-3 pb-1 pt-4 text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-500'
const ROW = 'flex min-h-10 items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition'
const ROW_ON = 'bg-brand-50 font-semibold text-brand-700'
const ROW_OFF = 'text-ink-700 hover:bg-muted hover:text-ink-900'
const ICON = 'h-[18px] w-[18px] shrink-0'

export function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { me, workspace, logout } = useAuth()
  const loc = useLocation()
  const { app, linked, back } = useTabApp()
  const { pinned } = usePinned()
  const { touch } = useRecent()
  const [toggled, setToggled] = useState<Record<string, boolean>>({})

  const appModule = moduleById(app)
  const nav = navOf(app)
  const current = navItemOf(loc.pathname)
  /** In a linked page, the sidebar keeps highlighting the function the user came from. */
  const originItem = linked ? navItemOf(back.split('?')[0]) : current
  const view = new URLSearchParams(loc.search).get('view') ?? ''
  const onHome = loc.pathname === '/'
  const onSettings = loc.pathname === SETTINGS_PATH

  const wsLink = (to: string, label: string, Icon: LucideIcon, on: boolean, count?: number) => (
    <Link to={to} onClick={onClose} aria-current={on ? 'page' : undefined} className={clsx('my-0.5', ROW, on ? ROW_ON : ROW_OFF)}>
      <Icon className={clsx(ICON, on ? 'text-brand-700' : 'text-ink-500')} strokeWidth={1.75} />{label}
      {count !== undefined && <span className={clsx('ml-auto min-w-5 rounded-md px-1.5 text-center text-xs', on ? 'bg-brand-100' : 'bg-muted text-ink-700')}>{count}</span>}
    </Link>
  )

  /** Sidebar of the launcher tab: overview, then categories; every module opens in a new tab. */
  const portalNav = (
    <>
      <div className={clsx(HEADING, '!pt-0')}>Tổng quan</div>
      {wsLink('/', 'Dashboard tổng quan', LayoutDashboard, onHome && !view)}
      {wsLink('/?view=all', 'Tất cả phân hệ', LayoutGrid, onHome && view === 'all')}
      {wsLink('/?view=pinned', 'Đã ghim', Star, onHome && view === 'pinned', pinned.length)}
      <div className={HEADING}>Nghiệp vụ</div>
      {CATEGORIES.map((c) => {
        const Icon = CAT_ICON[c.id] ?? Layers
        const expanded = toggled[c.id] ?? false
        return (
          <div key={c.id}>
            <button type="button" onClick={() => setToggled((t) => ({ ...t, [c.id]: !expanded }))} aria-expanded={expanded} className={clsx('my-0.5 w-full text-left', ROW, ROW_OFF)}>
              <Icon className={clsx(ICON, 'text-ink-500')} strokeWidth={1.75} />{c.label}
              <ChevronDown className={clsx('ml-auto h-4 w-4 text-ink-300 transition', expanded && 'rotate-180')} aria-hidden />
            </button>
            {expanded && (
              <div className="mb-1 ml-[21px] border-l border-ink-100 pl-2">
                {c.modules.map((mid) => {
                  const m = moduleById(mid)
                  if (!m) return null
                  const MIcon = m.icon
                  if (!canOpen(m.id, workspace)) return <div key={mid} className="my-0.5 flex min-h-9 cursor-not-allowed items-center gap-2.5 rounded-lg px-2.5 text-[13px] text-ink-500" title="Cần quyền cao hơn"><MIcon className="h-4 w-4 text-ink-300" strokeWidth={1.75} /><span className="flex-1 truncate">{m.label}</span><span className="rounded bg-muted px-1 text-[10px]">Hạn chế</span></div>
                  return (
                    <a key={mid} href={m.to} target="_blank" rel="noopener" onClick={() => { session.workspace = workspace?.id ?? null; touch(mid); onClose() }}
                      className={clsx('my-0.5 flex min-h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium', ROW_OFF)}>
                      <MIcon className="h-4 w-4 shrink-0 text-ink-500" strokeWidth={1.75} /><span className="flex-1 truncate">{m.label}</span>
                      <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-ink-300" aria-label="mở ở tab mới" />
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
      <Link to={linked || onSettings ? back : '/'} onClick={onClose}
        className={clsx('mb-3 flex min-h-10 items-center gap-2.5 rounded-lg border px-3 py-2 transition', linked ? 'border-brand-600 bg-brand-600 text-white hover:bg-brand-800' : 'border-ink-200 bg-white text-ink-700 hover:bg-subtle')}>
        <ArrowLeft className="h-4 w-4 shrink-0" aria-hidden />
        <span className="min-w-0 leading-tight">
          <span className="block truncate text-[13px] font-semibold">{linked ? `Quay lại ${originItem?.label ?? appModule.short}` : onSettings ? `Quay lại ${appModule.short}` : 'Tất cả phân hệ'}</span>
          {linked && <span className="block truncate text-[11px]">{appModule.label}</span>}
        </span>
      </Link>
      <div className="flex items-center gap-2.5 rounded-lg border border-ink-100 bg-subtle px-3 py-2.5">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg" style={{ background: categoryOf(app)?.bg, color: categoryOf(app)?.tone }}><appModule.icon className={ICON} strokeWidth={1.75} /></span>
        <div className="min-w-0">
          <div className="text-xs text-ink-500">{categoryOf(app)?.label}</div>
          <div className="text-[13px] font-semibold leading-snug text-ink-900">{appModule.label}</div>
        </div>
      </div>
      {!nav[0]?.group && <div className={HEADING}>Theo dõi chung</div>}
      {nav.map((n, i) => {
        const SIcon = n.icon
        const isOrigin = originItem?.to === n.to
        const on = !linked && !onSettings && isOrigin
        const related = (RELATED[n.to] ?? []).filter((to) => moduleOfPath(to) !== app && canOpen(moduleOfPath(to), workspace))
        const visiting = linked && isOrigin
        if (visiting && !related.includes(loc.pathname)) related.push(loc.pathname)
        return (
          <div key={n.to}>
            {n.group && n.group !== nav[i - 1]?.group && <div className={HEADING}>{n.group}</div>}
            <Link to={n.to} onClick={onClose} aria-current={on ? 'page' : undefined} className={clsx('my-0.5', ROW, on ? ROW_ON : visiting ? 'bg-muted text-ink-900' : ROW_OFF)}>
              <SIcon className={clsx(ICON, on ? 'text-brand-700' : 'text-ink-500')} strokeWidth={1.75} /><span className="truncate" title={n.label}>{n.label}</span>
            </Link>
            {(on || visiting) && related.length > 0 && (
              <div className="mb-1.5 ml-[21px] border-l border-ink-200 pl-2" aria-label={`Liên kết từ ${n.label}`}>
                {related.map((to) => {
                  const target = navItemOf(to)
                  const here = linked && loc.pathname === to
                  return (
                    <Link key={to} to={to} onClick={onClose} aria-current={here ? 'page' : undefined}
                      className={clsx('my-px flex items-start gap-2 rounded-lg px-2 py-1.5 text-[13px] leading-snug', here ? ROW_ON : 'font-medium text-ink-700 hover:bg-muted')}>
                      <CornerDownRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-300" aria-hidden />
                      <span className="min-w-0">{target?.label ?? to}<span className="block text-[11px] font-normal text-ink-500">{moduleById(moduleOfPath(to))?.short}</span></span>
                    </Link>
                  )
                })}
              </div>
            )}
          </div>
        )
      })}
      {linked && !originItem && current && (
        <div className="mt-3 rounded-lg border border-dashed border-brand-200 px-3 py-2 text-xs text-ink-700">Đang xem liên kết: <b>{current.label}</b></div>
      )}
    </>
  )

  return (
    <aside id="app-sidebar" aria-label="Điều hướng chính"
      className={clsx('fixed inset-y-0 left-0 z-50 flex w-64 max-w-[86vw] shrink-0 flex-col border-r border-ink-100 bg-white transition-[transform,visibility] xl:visible xl:static xl:z-auto xl:translate-x-0', open ? 'visible translate-x-0 shadow-xl' : 'invisible -translate-x-full')}>
      <div className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-ink-100 px-5">
        <Link to="/" onClick={onClose} className="flex min-w-0 items-center gap-2">
          <img src={wordmark} alt="COMS-FLOW" className="h-10 w-auto object-contain object-left" />
          <span className="rounded-md bg-brand-50 px-1.5 py-0.5 text-[11px] font-bold text-brand-700">ERP</span>
        </Link>
        <button type="button" className="grid h-10 w-10 place-items-center rounded-lg text-ink-500 hover:bg-muted xl:hidden" onClick={onClose} aria-label="Đóng menu"><X className="h-5 w-5" /></button>
      </div>
      <nav className="scroll-thin flex-1 overflow-y-auto px-3 py-4">{appNav || portalNav}</nav>
      <div className="border-t border-ink-100 p-3">
        <div className="flex items-center gap-2.5 px-1">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand-100 text-sm font-semibold text-brand-800" aria-hidden>{initialOf(me)}</span>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[13px] font-semibold text-ink-900">{me?.full_name || me?.email}</div>
            <div className="truncate text-xs text-ink-500">{workspace ? ROLE_LABEL[workspace.role] ?? workspace.role : 'Chưa có workspace'}</div>
          </div>
          <Link to={SETTINGS_PATH} onClick={onClose} aria-label="Cài đặt tài khoản" title="Cài đặt tài khoản" className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 hover:bg-muted hover:text-ink-900"><Settings className="h-[18px] w-[18px]" strokeWidth={1.75} /></Link>
        </div>
        <button type="button" onClick={logout} title="Đăng xuất áp dụng cho mọi tab" className={clsx('mt-2 w-full', ROW, ROW_OFF)}><LogOut className={clsx(ICON, 'text-ink-500')} strokeWidth={1.75} />Đăng xuất</button>
      </div>
    </aside>
  )
}
