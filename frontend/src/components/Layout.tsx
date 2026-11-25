import clsx from 'clsx'
import { useState } from 'react'
import {
  BarChart3, Boxes, Factory, Megaphone, RotateCcw, ShoppingCart, Wallet, Database, LogOut, LayoutDashboard,
  CalendarDays, ChevronDown, Layers, Lightbulb, Menu, Package as PackageIcon, Star, X,
  Upload, Calculator, Receipt, Store, FileText, Landmark, BellRing, Settings, Scale, Music2, ShoppingBag, Package, Warehouse, Handshake,
  Users, SlidersHorizontal, ClipboardList, ListOrdered, Truck, type LucideIcon,
} from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { PeriodPicker } from './ui'
import { MODULE_NAV, MODULE_TITLE } from '../lib/modules'
import type { ModuleId } from '../lib/types'
import { CATEGORIES, categoryOf, usePinned, useRecent } from '../lib/hub'
import wordmark from '../assets/comsflow-wordmark.png'
import mark from '../assets/comsflow-mark.png'

interface Item { to: string; label: string; icon: LucideIcon; end?: boolean }

export const FINANCE_NAV: Item[] = [
  { to: '/finance', label: 'Tổng quan', icon: LayoutDashboard, end: true },
  { to: '/finance/tiktok', label: 'P&L TikTok', icon: Music2 },
  { to: '/finance/shopee', label: 'P&L Shopee', icon: ShoppingBag },
  { to: '/finance/retail', label: 'Bán lẻ', icon: Store },
  { to: '/finance/imports', label: 'Trung tâm dữ liệu', icon: Upload },
  { to: '/finance/costs', label: 'Giá vốn & SKU', icon: Calculator },
  { to: '/finance/expenses', label: 'Chi phí', icon: Receipt },
  { to: '/finance/reports', label: 'Báo cáo đã lưu', icon: FileText },
  { to: '/finance/cashbook', label: 'Dòng tiền & kế hoạch', icon: Landmark },
  { to: '/finance/reconcile', label: 'Đối soát', icon: Scale },
  { to: '/finance/alerts', label: 'Cảnh báo', icon: BellRing },
  { to: '/finance/settings', label: 'Thiết lập', icon: Settings },
]

export const MASTER_NAV: Item[] = [
  { to: '/master/products', label: 'Sản phẩm & SKU', icon: Package },
  { to: '/master/shops', label: 'Kênh bán / Shop / Sàn', icon: Store },
  { to: '/master/warehouses', label: 'Kho & vị trí kho', icon: Warehouse },
  { to: '/master/partners', label: 'Đối tác', icon: Handshake },
  { to: '/master/accounts', label: 'Tài khoản & phân quyền', icon: Users },
  { to: '/master/config', label: 'Giá vốn & cấu hình', icon: SlidersHorizontal },
]

export const ORDERS_NAV: Item[] = [
  { to: '/orders', label: 'Đồng bộ & tổng quan', icon: ClipboardList, end: true },
  { to: '/orders/list', label: 'Danh sách đơn', icon: ListOrdered },
  { to: '/orders/sales', label: 'Đơn sỉ & nội bộ', icon: Truck },
]

/** The 8 ERP modules of the COMS-FLOW map. Finance is the module delivered in V1. */
export const MODULES: { id: string; label: string; desc: string; icon: LucideIcon; ready: boolean; to?: string }[] = [
  { id: 'master', label: 'Master Data', desc: 'Sản phẩm & SKU, kênh bán, kho, đối tác, tài khoản, bảng giá vốn', icon: Database, ready: true, to: '/master/products' },
  { id: 'marketing', label: 'Marketing / KOC Hub', desc: 'KOC, agency, booking, video/live, ngân sách', icon: Megaphone, ready: true, to: '/marketing' },
  { id: 'orders', label: 'Đơn hàng & Bán hàng đa kênh', desc: 'TikTok Shop, Shopee, bán lẻ, đơn sỉ/nội bộ', icon: ShoppingCart, ready: true, to: '/orders' },
  { id: 'wms', label: 'Kho vận / WMS', desc: 'Quét vận đơn, đối soát xuất kho, bàn giao vận chuyển', icon: Boxes, ready: true, to: '/wms' },
  { id: 'returns', label: 'Hàng hoàn / Reverse Ops', desc: 'Nhập hoàn/hủy, kiểm đếm, xử lý hậu mãi', icon: RotateCcw, ready: true, to: '/returns' },
  { id: 'production', label: 'Quản lý sản xuất', desc: 'Dự kiến sản xuất, lệnh sản xuất, nhập hàng về', icon: Factory, ready: true, to: '/production' },
  { id: 'finance', label: 'Tài chính / P&L ERP', desc: 'Doanh thu, giá vốn, ADS, chi phí, lợi nhuận, đối soát', icon: Wallet, ready: true, to: '/finance' },
  { id: 'bi', label: 'BI / Dashboard & Quản trị', desc: 'KPI theo phòng ban, cảnh báo bất thường, audit log', icon: BarChart3, ready: true, to: '/bi' },
]

const CAT_ICON: Record<string, LucideIcon> = { warehouse: PackageIcon, sales: ShoppingCart, finance: Wallet, admin: Database }
const MODULE_IDS = ['finance', 'master', 'orders', 'wms', 'marketing', 'returns', 'production', 'bi']

export default function Layout() {
  const { me, workspace, logout, selectWorkspace } = useAuth()
  const loc = useLocation()
  const { pinned } = usePinned()
  const { touch } = useRecent()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [toggled, setToggled] = useState<Record<string, boolean>>({})
  const seg = loc.pathname.split('/')[1] ?? ''
  const active = MODULE_IDS.includes(seg) ? seg : ''
  const subNav: Item[] = active === 'finance' ? FINANCE_NAV : active === 'master' ? MASTER_NAV : active === 'orders' ? ORDERS_NAV : (MODULE_NAV[active] ?? [])
  const activeModule = MODULES.find((m) => m.id === active)
  const crumb = activeModule ? activeModule.label : (MODULE_TITLE[active] ?? 'Tổng quan')
  const can = workspace?.can
  const allowed = (id: string) => (can?.modules ? !!can.modules[id as ModuleId]?.read : true)
  const view = new URLSearchParams(loc.search).get('view') ?? ''
  const onHome = loc.pathname === '/'
  const close = () => setMobileOpen(false)
  const isOpen = (catId: string) => toggled[catId] ?? (categoryOf(active)?.id === catId)
  const initial = (me?.full_name || me?.email || '?').trim().charAt(0).toUpperCase()

  const wsLink = (to: string, label: string, Icon: LucideIcon, on: boolean, count?: number) => (
    <Link to={to} onClick={close} className={clsx('my-0.5 flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-semibold transition', on ? 'bg-brand-50 text-[#c45b09] shadow-[inset_3px_0_var(--color-brand-500)]' : 'text-[#727272] hover:bg-brand-50 hover:text-[#bc5105]')}>
      <Icon className={clsx('h-[18px] w-[18px] shrink-0', on && 'text-brand-500')} />{label}
      {count !== undefined && <span className={clsx('ml-auto min-w-6 rounded-lg px-1.5 py-0.5 text-center text-[11px]', on ? 'bg-brand-100 text-[#b15007]' : 'bg-[#f4f2ef] text-[#8e8580]')}>{count}</span>}
    </Link>
  )

  const sidebar = (
    <aside className={clsx('fixed inset-y-0 left-0 z-50 flex w-[262px] flex-col border-r border-ink-100 bg-white px-4 pb-4 pt-6 shadow-[4px_0_20px_rgba(42,36,30,0.025)] transition-transform md:static md:z-auto md:translate-x-0 md:shadow-none', mobileOpen ? 'translate-x-0' : '-translate-x-[110%]')} aria-label="Điều hướng chính">
      <div className="flex items-start justify-between px-2 pb-6">
        <NavLink to="/" onClick={close} className="block min-w-0">
          <img src={wordmark} alt="COMS-FLOW" className="h-auto w-[190px] max-w-full object-contain object-left" />
          <span className="ml-0.5 mt-1.5 block text-[9px] font-bold uppercase tracking-[0.18em] text-[#99908c]">ERP · Workspace</span>
        </NavLink>
        <button className="rounded-lg p-1.5 text-ink-500 hover:bg-ink-50 md:hidden" onClick={close} aria-label="Đóng menu"><X className="h-5 w-5" /></button>
      </div>
      <nav className="scroll-thin -mr-2 flex-1 overflow-y-auto pr-2">
        <div className="px-3 pb-2 pt-1 text-[10px] font-bold uppercase tracking-[0.13em] text-ink-300">Không gian làm việc</div>
        {wsLink('/', 'Tổng quan', LayoutDashboard, onHome && !view)}
        {wsLink('/?view=all', 'Tất cả ứng dụng', Layers, onHome && view === 'all')}
        {wsLink('/?view=pinned', 'Đã ghim', Star, onHome && view === 'pinned', pinned.length)}

        <div className="px-3 pb-2 pt-6 text-[10px] font-bold uppercase tracking-[0.13em] text-ink-300">Danh mục</div>
        {CATEGORIES.map((c) => {
          const Icon = CAT_ICON[c.id] ?? Layers
          const open = isOpen(c.id)
          const hasActive = categoryOf(active)?.id === c.id
          return (
            <div key={c.id}>
              <button type="button" onClick={() => setToggled((t) => ({ ...t, [c.id]: !open }))} aria-expanded={open}
                className={clsx('my-0.5 flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] font-semibold transition', hasActive ? 'text-[#c45b09]' : 'text-[#727272] hover:bg-brand-50 hover:text-[#bc5105]')}>
                <Icon className={clsx('h-[18px] w-[18px] shrink-0', hasActive && 'text-brand-500')} />{c.label}
                <span className="ml-auto flex items-center gap-1.5">
                  <span className="min-w-6 rounded-lg bg-[#f4f2ef] px-1.5 py-0.5 text-center text-[11px] text-[#8e8580]">{c.modules.length}</span>
                  <ChevronDown className={clsx('h-3.5 w-3.5 text-ink-300 transition', open && 'rotate-180')} />
                </span>
              </button>
              {open && (
                <div className="mb-1 ml-[22px] border-l border-ink-100 pl-2">
                  {c.modules.map((mid) => {
                    const m = MODULES.find((x) => x.id === mid)
                    if (!m) return null
                    const MIcon = m.icon
                    const ok = m.ready && allowed(m.id)
                    if (!ok) return <div key={mid} className="my-0.5 flex cursor-not-allowed items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] text-ink-300" title="Cần quyền cao hơn"><MIcon className="h-4 w-4" /><span className="flex-1 truncate">{m.label}</span><span className="rounded bg-ink-50 px-1 text-[9px]">Hạn chế</span></div>
                    const on = active === mid
                    return (
                      <div key={mid}>
                        <NavLink to={m.to!} onClick={() => { touch(mid); close() }} className={clsx('my-0.5 flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] font-semibold transition', on ? 'bg-brand-50 text-[#c45b09]' : 'text-[#6b6b6b] hover:bg-brand-50 hover:text-[#bc5105]')}>
                          <MIcon className={clsx('h-4 w-4 shrink-0', on && 'text-brand-500')} /><span className="truncate">{m.label}</span>
                        </NavLink>
                        {on && subNav.length > 0 && (
                          <div className="mb-1 ml-3 border-l border-brand-100 pl-2">
                            {subNav.map((n) => {
                              const SIcon = n.icon
                              return (
                                <NavLink key={n.to} to={n.to} end={n.end} onClick={close} className={({ isActive }) => clsx('my-px flex items-center gap-2 rounded-md px-2 py-1.5 text-[12px] transition', isActive ? 'bg-brand-500 font-semibold text-white' : 'font-medium text-[#777] hover:bg-ink-50 hover:text-ink-800')}>
                                  <SIcon className="h-3.5 w-3.5 shrink-0" /><span className="truncate">{n.label}</span>
                                </NavLink>
                              )
                            })}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )
        })}
      </nav>
      <div className={clsx('my-3 rounded-2xl border border-[#f8e4d4] bg-gradient-to-br from-[#fff5eb] to-[#fffbf7] p-3.5', !onHome && 'hidden')}>
        <span className="mb-2 grid h-8 w-8 place-items-center rounded-[9px] bg-[#ffe5d0] text-brand-500"><Lightbulb className="h-[18px] w-[18px]" /></span>
        <strong className="mb-1 block text-xs font-bold text-[#5b4c41]">Không gian COMS-FLOW</strong>
        <p className="text-[11px] leading-relaxed text-[#8a796d]">Toàn bộ phân hệ ERP dùng chung một nguồn dữ liệu — chọn danh mục để mở phân hệ cần làm việc.</p>
      </div>
      <div className="flex items-center gap-2.5 border-t border-ink-100 px-2 pb-0.5 pt-3.5">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[10px] border border-[#ffe4ce] bg-[#fff6ec]"><img src={mark} alt="" className="h-[22px] w-[22px] object-contain" /></span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-bold text-ink-700">{me?.full_name || me?.email}</div>
          <div className="truncate text-[10px] text-[#99918d]">{workspace ? `${workspace.name} · ${workspace.role}` : 'Chưa có workspace'}</div>
        </div>
        <button onClick={logout} title="Đăng xuất" aria-label="Đăng xuất" className="rounded-lg p-1.5 text-ink-500 hover:bg-brand-50 hover:text-brand-500"><LogOut className="h-4 w-4" /></button>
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
              <span className="workspace-text">{workspace?.name ?? 'Workspace'}</span><span className="text-lg text-[#cbd3e2]">/</span><b className="font-bold text-[#555]">{crumb}</b>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {active && active !== 'master' && <PeriodPicker />}
            <span className="hidden items-center gap-1.5 text-xs font-semibold text-[#7d889d] lg:flex"><CalendarDays className="h-4 w-4" />{new Date().toLocaleDateString('vi-VN', { weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' })}</span>
            {me && me.workspaces.length > 1 && (
              <select className="!w-auto" value={workspace?.id ?? ''} onChange={(e) => selectWorkspace(e.target.value)} aria-label="Workspace">
                {me.workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            )}
            <span className="grid h-9 w-9 place-items-center rounded-[11px] border border-[#f6e3d0] bg-[#fff8f1] text-sm font-extrabold text-brand-500" title={me?.email}>{initial}</span>
          </div>
        </header>
        {subNav.length > 0 && (
          <nav className="flex gap-1 overflow-x-auto border-b border-ink-100 bg-white px-2 py-1.5 md:hidden">
            {subNav.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => clsx('whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-semibold', isActive ? 'bg-brand-500 text-white' : 'text-ink-700')}>{n.label}</NavLink>
            ))}
          </nav>
        )}
        <main className="flex-1 overflow-y-auto p-4 sm:p-6 md:px-8"><div className="mx-auto max-w-7xl"><Outlet /></div></main>
      </div>
    </div>
  )
}
