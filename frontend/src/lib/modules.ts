import {
  ArrowLeftRight, BarChart3, BellRing, Boxes, ClipboardCheck, ClipboardList, Database, Gift, Handshake, History, LayoutDashboard, LineChart, Megaphone, PackageCheck, PackageOpen, PackageSearch, Plug, RefreshCw, Scale, ScanLine, ScrollText, Shirt, SlidersHorizontal, Target, TrendingUp, Truck, Upload, Users, Video, Wallet, Wrench, type LucideIcon,
} from 'lucide-react'

/** ``group``: optional sidebar heading; consecutive items with the same group are listed under it. */
export interface NavItem { to: string; label: string; icon: LucideIcon; end?: boolean; group?: string }

/** Sub-navigation of the operational modules (Finance / Master Data / Orders keep theirs in components/Layout.tsx). */
export const MODULE_NAV: Record<string, NavItem[]> = {
  wms: [
    { to: '/wms', label: 'Quét vận đơn', icon: ScanLine, end: true },
    { to: '/wms/shipments', label: 'Danh sách vận đơn', icon: PackageSearch },
    { to: '/wms/reconcile', label: 'Đối soát xuất kho', icon: Scale },
    { to: '/wms/handovers', label: 'Bàn giao vận chuyển', icon: Truck },
    { to: '/wms/reports', label: 'Báo cáo & thống kê', icon: BarChart3 },
    { to: '/wms/staff', label: 'Nhân viên & ca làm việc', icon: Users },
    { to: '/wms/data', label: 'Nhập dữ liệu / tác vụ dữ liệu', icon: Upload },
  ],
  marketing: [
    { to: '/marketing', label: 'Tổng quan & hiệu quả', icon: LineChart, end: true },
    { to: '/marketing/comparison', label: 'Shop và Agency', icon: ArrowLeftRight },
    { to: '/marketing/kocs', label: 'Danh sách KOC & tài khoản TikTok', icon: Users },
    { to: '/marketing/agencies', label: 'Agency', icon: Handshake },
    { to: '/marketing/campaigns', label: 'Booking & chiến dịch', icon: Megaphone },
    { to: '/marketing/samples', label: 'Đơn hàng mẫu', icon: Gift },
    { to: '/marketing/products', label: 'Sản phẩm & SKU gửi mẫu', icon: PackageSearch },
    { to: '/marketing/content', label: 'Video / LIVE / Follow-up', icon: Video },
    { to: '/marketing/datacenter', label: 'TikTok Data Center', icon: Database },
    { to: '/marketing/matching', label: 'Đối soát tài khoản TikTok', icon: RefreshCw },
    { to: '/marketing/payments', label: 'Đối soát & thanh toán', icon: Scale },
    { to: '/marketing/budget', label: 'Ngân sách & chi phí', icon: Wallet },
    { to: '/marketing/staff', label: 'Hiệu suất nhân viên booking', icon: ClipboardCheck },
  ],
  returns: [
    { to: '/returns', label: 'Báo cáo & tỷ lệ hoàn', icon: LineChart, end: true },
    { to: '/returns/import', label: 'Nhập dữ liệu hoàn / hủy', icon: Upload },
    { to: '/returns/receiving', label: 'Nhận kiện chưa kiểm', icon: PackageOpen },
    { to: '/returns/inspection', label: 'Trạm kiểm đếm', icon: ClipboardCheck },
    { to: '/returns/reconcile', label: 'Đối soát giao hoàn', icon: Scale },
    { to: '/returns/aftercare', label: 'Xử lý hậu mãi', icon: Wrench },
    { to: '/returns/config', label: 'Cấu hình tình trạng', icon: SlidersHorizontal },
  ],
  production: [
    { to: '/production', label: 'Tổng quan', icon: LayoutDashboard, end: true },
    { to: '/production/samples', label: 'Hồ sơ mẫu', icon: Shirt, group: '01 · Sản xuất mẫu' },
    { to: '/production/orders', label: 'Đơn sản xuất', icon: ClipboardList, group: '02 · Sản xuất' },
    { to: '/production/forecast', label: 'Đề xuất gối hàng', icon: TrendingUp, group: '02 · Sản xuất' },
    { to: '/production/history', label: 'Lịch sử & giao nhận', icon: History, group: '02 · Sản xuất' },
    { to: '/production/deleted', label: 'Lệnh đã xóa', icon: ScrollText, group: '02 · Sản xuất' },
    { to: '/production/receiving', label: 'Hàng về (cộng dồn)', icon: PackageCheck, group: '03 · Chất lượng' },
    { to: '/production/qc', label: 'QC hàng về', icon: ClipboardCheck, group: '03 · Chất lượng' },
    { to: '/production/defects', label: 'Danh sách hàng lỗi', icon: Wrench, group: '04 · Hàng lỗi / hỏng' },
    { to: '/production/products', label: 'SKU & ảnh', icon: PackageOpen, group: 'Thiết lập chung' },
    { to: '/production/formula', label: 'Công thức gối', icon: SlidersHorizontal, group: 'Thiết lập chung' },
    { to: '/production/qc-criteria', label: 'Tiêu chí QC', icon: Scale, group: 'Thiết lập chung' },
    { to: '/production/permissions', label: 'Phân quyền', icon: Users, group: 'Thiết lập chung' },
    { to: '/production/workshops', label: 'Xưởng', icon: Handshake, group: 'Thiết lập chung' },
    { to: '/production/config', label: 'Nguồn dữ liệu', icon: Upload, group: 'Thiết lập chung' },
    { to: '/production/analysis', label: 'Dữ liệu bán hàng', icon: BarChart3, group: 'Thiết lập chung' },
    { to: '/production/archive', label: 'Chứng từ & ảnh', icon: PackageSearch, group: 'Thiết lập chung' },
    { to: '/production/legacy', label: 'Tra cứu hàng về cũ', icon: Database, group: 'Thiết lập chung' },
    { to: '/production/stock', label: 'Sổ kho ERP', icon: Boxes, group: 'Thiết lập chung' },
  ],
  bi: [
    { to: '/bi', label: 'Dashboard tổng quan', icon: LayoutDashboard, end: true },
    { to: '/bi/kpi', label: 'KPI theo phòng ban', icon: Target },
    { to: '/bi/alerts', label: 'Cảnh báo bất thường', icon: BellRing },
    { to: '/bi/audit', label: 'Audit log', icon: ScrollText },
    { to: '/bi/data', label: 'Import / Export', icon: ArrowLeftRight },
    { to: '/bi/api', label: 'API / tích hợp', icon: Plug },
  ],
}

export const MODULE_TITLE: Record<string, string> = {
  wms: 'Kho vận / WMS',
  marketing: 'Marketing / KOC Hub',
  returns: 'Hàng hoàn / Reverse Ops',
  production: 'Quản lý sản xuất',
  bi: 'BI / Dashboard & Quản trị',
}
