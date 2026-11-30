import {
  BarChart3, BellRing, Boxes, Calculator, ClipboardList, Database, Factory, FileText, Handshake, Landmark, LayoutDashboard, ListOrdered, Megaphone, Music2,
  Package, Receipt, RotateCcw, Scale, Settings, ShoppingBag, ShoppingCart, SlidersHorizontal, Store, Truck, Upload, Users, Wallet, Warehouse, type LucideIcon,
} from 'lucide-react'
import { MODULE_NAV, type NavItem } from './modules'
import type { ModuleId, Workspace } from './types'

/** The app registry: every ERP module opens as its own browser tab with only its own functions in the sidebar. */
export interface AppModule { id: ModuleId; label: string; short: string; desc: string; icon: LucideIcon; to: string }

export const MODULES: AppModule[] = [
  { id: 'master', short: 'Master Data', label: 'Master Data', desc: 'Sản phẩm & SKU, kênh bán, kho, đối tác, tài khoản, bảng giá vốn', icon: Database, to: '/master/products' },
  { id: 'marketing', short: 'KOC Hub', label: 'Marketing / KOC Hub', desc: 'KOC, agency, booking, video/live, ngân sách', icon: Megaphone, to: '/marketing' },
  { id: 'orders', short: 'Đơn hàng', label: 'Đơn hàng & Bán hàng đa kênh', desc: 'TikTok Shop, Shopee, bán lẻ, đơn sỉ/nội bộ', icon: ShoppingCart, to: '/orders' },
  { id: 'wms', short: 'Kho vận', label: 'Kho vận / WMS', desc: 'Quét vận đơn, đối soát xuất kho, bàn giao vận chuyển', icon: Boxes, to: '/wms' },
  { id: 'returns', short: 'Hàng hoàn', label: 'Hàng hoàn / Reverse Ops', desc: 'Nhập hoàn/hủy, kiểm đếm, xử lý hậu mãi', icon: RotateCcw, to: '/returns' },
  { id: 'production', short: 'Sản xuất', label: 'Quản lý sản xuất', desc: 'Mẫu chốt, lệnh sản xuất, hàng về, QC, hàng lỗi', icon: Factory, to: '/production' },
  { id: 'finance', short: 'Tài chính', label: 'Tài chính / P&L ERP', desc: 'Doanh thu, giá vốn, ADS, chi phí, lợi nhuận, đối soát', icon: Wallet, to: '/finance' },
  { id: 'bi', short: 'BI', label: 'BI / Dashboard & Quản trị', desc: 'KPI theo phòng ban, cảnh báo bất thường, audit log', icon: BarChart3, to: '/bi' },
]

const FINANCE_NAV: NavItem[] = [
  { to: '/finance', label: 'Tổng quan', icon: LayoutDashboard, end: true },
  { to: '/finance/tiktok', label: 'P&L TikTok', icon: Music2, group: 'Lãi lỗ theo kênh' },
  { to: '/finance/shopee', label: 'P&L Shopee', icon: ShoppingBag, group: 'Lãi lỗ theo kênh' },
  { to: '/finance/retail', label: 'Bán lẻ', icon: Store, group: 'Lãi lỗ theo kênh' },
  { to: '/finance/imports', label: 'Trung tâm dữ liệu', icon: Upload, group: 'Dữ liệu & chi phí' },
  { to: '/finance/costs', label: 'Giá vốn & SKU', icon: Calculator, group: 'Dữ liệu & chi phí' },
  { to: '/finance/expenses', label: 'Chi phí', icon: Receipt, group: 'Dữ liệu & chi phí' },
  { to: '/finance/reports', label: 'Báo cáo đã lưu', icon: FileText, group: 'Dữ liệu & chi phí' },
  { to: '/finance/cashbook', label: 'Dòng tiền & kế hoạch', icon: Landmark, group: 'Kiểm soát' },
  { to: '/finance/reconcile', label: 'Đối soát', icon: Scale, group: 'Kiểm soát' },
  { to: '/finance/alerts', label: 'Cảnh báo', icon: BellRing, group: 'Kiểm soát' },
  { to: '/finance/settings', label: 'Thiết lập', icon: Settings, group: 'Thiết lập' },
]

const MASTER_NAV: NavItem[] = [
  { to: '/master/products', label: 'Sản phẩm & SKU', icon: Package, group: 'Hàng hóa & kênh' },
  { to: '/master/shops', label: 'Kênh bán / Shop / Sàn', icon: Store, group: 'Hàng hóa & kênh' },
  { to: '/master/warehouses', label: 'Kho & vị trí kho', icon: Warehouse, group: 'Hàng hóa & kênh' },
  { to: '/master/partners', label: 'Đối tác', icon: Handshake, group: 'Đối tác & tài khoản' },
  { to: '/master/accounts', label: 'Tài khoản & phân quyền', icon: Users, group: 'Đối tác & tài khoản' },
  { to: '/master/config', label: 'Giá vốn & cấu hình', icon: SlidersHorizontal, group: 'Thiết lập' },
]

const ORDERS_NAV: NavItem[] = [
  { to: '/orders', label: 'Đồng bộ & tổng quan', icon: ClipboardList, end: true, group: 'Bán hàng đa kênh' },
  { to: '/orders/list', label: 'Danh sách đơn', icon: ListOrdered, group: 'Bán hàng đa kênh' },
  { to: '/orders/sales', label: 'Đơn sỉ & nội bộ', icon: Truck, group: 'Bán hàng đa kênh' },
]

export function navOf(moduleId: string): NavItem[] {
  if (moduleId === 'finance') return FINANCE_NAV
  if (moduleId === 'master') return MASTER_NAV
  if (moduleId === 'orders') return ORDERS_NAV
  return MODULE_NAV[moduleId] ?? []
}

export const moduleById = (id: string): AppModule | undefined => MODULES.find((m) => m.id === id)

export const moduleOfPath = (pathname: string): ModuleId | '' => moduleById(pathname.split('/')[1] ?? '')?.id ?? ''

/** The function (sidebar entry) a path belongs to: exact match first, then the longest non-`end` prefix. */
export function navItemOf(pathname: string): NavItem | undefined {
  const nav = navOf(moduleOfPath(pathname))
  return nav.find((n) => n.to === pathname) ?? nav.filter((n) => !n.end && pathname.startsWith(`${n.to}/`)).sort((a, b) => b.to.length - a.to.length)[0]
}

/**
 * Cross-module shortcuts, attached under the function they relate to. Following one keeps the tab (and its sidebar) on the
 * current app and shows a back button. Add a line here when a function starts depending on another module's data.
 */
export const RELATED: Record<string, string[]> = {
  '/wms': ['/orders/list'],
  '/wms/shipments': ['/orders/list'],
  '/wms/reconcile': ['/orders/list', '/returns/reconcile'],
  '/wms/handovers': ['/returns/receiving'],
  '/wms/data': ['/orders', '/master/partners', '/master/warehouses'],
  '/returns/receiving': ['/wms/staff'],
  '/returns/aftercare': ['/production/stock'],
  '/returns/import': ['/orders/list'],
  '/returns/inspection': ['/production/stock'],
  '/returns/reconcile': ['/orders/list', '/wms/shipments'],
  '/production/forecast': ['/master/products'],
  '/production/orders': ['/master/partners'],
  '/production/history': ['/finance/costs'],
  '/production/analysis': ['/orders'],
  '/production/products': ['/master/products'],
  '/production/workshops': ['/master/partners'],
  '/production/permissions': ['/master/accounts'],
  '/production/stock': ['/master/warehouses'],
  '/marketing/kocs': ['/master/partners'],
  '/marketing/agencies': ['/master/partners'],
  '/marketing/samples': ['/orders/sales', '/wms/shipments'],
  '/marketing/products': ['/master/products', '/finance/costs'],
  '/marketing/datacenter': ['/master/shops'],
  '/marketing/payments': ['/finance/cashbook'],
  '/marketing/budget': ['/finance/expenses'],
  '/orders': ['/finance/imports', '/master/products'],
  '/orders/list': ['/wms/shipments', '/returns/import'],
  '/orders/sales': ['/wms/shipments', '/master/partners'],
  '/finance/retail': ['/orders/list'],
  '/finance/imports': ['/orders'],
  '/finance/costs': ['/master/products'],
  '/finance/cashbook': ['/marketing/payments'],
  '/master/products': ['/finance/costs'],
  '/master/shops': ['/orders'],
  '/master/warehouses': ['/production/stock'],
  '/master/partners': ['/marketing/kocs', '/production/orders'],
}

/** Same rule as the route table in App.tsx: a hidden module must not be offered as a link. */
export function canOpen(moduleId: string, workspace: Workspace | null): boolean {
  if (!workspace) return false
  if (moduleId === 'finance') return workspace.finance_access
  if (moduleId === 'orders') return !!workspace.can.orders_read
  if (moduleId === 'master') return true
  return !!workspace.can.modules?.[moduleId as ModuleId]?.read
}
