import {
  ArrowLeftRight, BarChart3, BellRing, Boxes, ClipboardCheck, ClipboardList, Database, Gift, Handshake, History, LayoutDashboard, LineChart, Megaphone, PackageCheck, PackageOpen, PackageSearch, Plug, RefreshCw, Scale, ScanLine, ScrollText, SlidersHorizontal, Target, TrendingUp, Truck, Upload, Users, Video, Wallet, Wrench, type LucideIcon,
} from 'lucide-react'

export interface NavItem { to: string; label: string; icon: LucideIcon; end?: boolean }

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
    { to: '/marketing/kocs', label: 'Danh sách KOC & tài khoản TikTok', icon: Users },
    { to: '/marketing/agencies', label: 'Agency', icon: Handshake },
    { to: '/marketing/campaigns', label: 'Booking & chiến dịch', icon: Megaphone },
    { to: '/marketing/samples', label: 'Đơn hàng mẫu', icon: Gift },
    { to: '/marketing/content', label: 'Video / LIVE / Follow-up', icon: Video },
    { to: '/marketing/datacenter', label: 'TikTok Data Center', icon: Database },
    { to: '/marketing/payments', label: 'Đối soát & thanh toán', icon: Scale },
    { to: '/marketing/budget', label: 'Ngân sách & chi phí', icon: Wallet },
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
    { to: '/production', label: 'Dự kiến sản xuất', icon: TrendingUp, end: true },
    { to: '/production/orders', label: 'Lệnh sản xuất', icon: ClipboardList },
    { to: '/production/receipts', label: 'Nhập hàng về', icon: PackageCheck },
    { to: '/production/auto', label: 'Nhập hàng tự động', icon: RefreshCw },
    { to: '/production/history', label: 'Lịch sử & giao nhận', icon: History },
    { to: '/production/analysis', label: 'Phân tích bán hàng', icon: BarChart3 },
    { to: '/production/stock', label: 'Tồn kho', icon: Boxes },
    { to: '/production/config', label: 'Thiết lập sản phẩm & dữ liệu', icon: SlidersHorizontal },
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
