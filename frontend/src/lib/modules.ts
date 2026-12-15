import {
  ArrowLeftRight, BarChart3, BellRing, BookOpen, Boxes, ClipboardCheck, ClipboardList, Database, FilePlus2, Gift, Handshake, HeartHandshake, LayoutDashboard, LineChart, Megaphone, PackageCheck, PackageOpen, PackageSearch, Plug, RefreshCw, Scale, ScanLine, ScrollText, Shirt, SlidersHorizontal, Target, TrendingUp, Truck, Upload, Users, Video, Wallet, Wrench, type LucideIcon,
} from 'lucide-react'

/** ``group``: optional sidebar heading; consecutive items with the same group are listed under it. */
export interface NavItem { to: string; label: string; icon: LucideIcon; end?: boolean; group?: string; also?: string[] }

/** Sub-navigation of the operational modules (Finance / Master Data / Orders keep theirs in components/Layout.tsx). */
export const MODULE_NAV: Record<string, NavItem[]> = {
  wms: [
    { to: '/wms', label: 'Quét vận đơn', icon: ScanLine, end: true, group: 'Xuất kho' },
    { to: '/wms/shipments', label: 'Danh sách vận đơn', icon: PackageSearch, group: 'Xuất kho' },
    { to: '/wms/reconcile', label: 'Đối soát xuất kho', icon: Scale, group: 'Xuất kho' },
    { to: '/wms/handovers', label: 'Bàn giao vận chuyển', icon: Truck, group: 'Xuất kho' },
    { to: '/wms/reports', label: 'Báo cáo & thống kê', icon: BarChart3, group: 'Quản lý' },
    { to: '/wms/staff', label: 'Nhân viên & ca làm việc', icon: Users, group: 'Quản lý' },
    { to: '/wms/data', label: 'Nhập dữ liệu / tác vụ dữ liệu', icon: Upload, group: 'Quản lý' },
  ],
  marketing: [
    { to: '/marketing', label: 'Tổng quan & hiệu quả', icon: LineChart, end: true },
    { to: '/marketing/comparison', label: 'Shop và Agency', icon: ArrowLeftRight },
    { to: '/marketing/kocs', label: 'Danh sách KOC & tài khoản TikTok', icon: Users, group: 'KOC & booking' },
    { to: '/marketing/agencies', label: 'Agency', icon: Handshake, group: 'KOC & booking' },
    { to: '/marketing/campaigns', label: 'Booking & chiến dịch', icon: Megaphone, group: 'KOC & booking' },
    { to: '/marketing/samples', label: 'Đơn hàng mẫu', icon: Gift, group: 'KOC & booking' },
    { to: '/marketing/products', label: 'Sản phẩm & SKU gửi mẫu', icon: PackageSearch, group: 'KOC & booking' },
    { to: '/marketing/content', label: 'Video / LIVE / Follow-up', icon: Video, group: 'KOC & booking' },
    { to: '/marketing/datacenter', label: 'TikTok Data Center', icon: Database, group: 'Dữ liệu TikTok' },
    { to: '/marketing/matching', label: 'Đối soát tài khoản TikTok', icon: RefreshCw, group: 'Dữ liệu TikTok' },
    { to: '/marketing/payments', label: 'Đối soát & thanh toán', icon: Scale, group: 'Chi phí & hiệu suất' },
    { to: '/marketing/budget', label: 'Ngân sách & chi phí', icon: Wallet, group: 'Chi phí & hiệu suất' },
    { to: '/marketing/staff', label: 'Hiệu suất nhân viên booking', icon: ClipboardCheck, group: 'Chi phí & hiệu suất' },
  ],
  returns: [
    { to: '/returns', label: 'Tổng quan', icon: LayoutDashboard, end: true, group: 'Không gian làm việc' },
    { to: '/returns/reports', label: 'Báo cáo & tỷ lệ hoàn', icon: LineChart, group: 'Không gian làm việc' },
    { to: '/returns/receiving', label: 'Nhận kiện chưa kiểm', icon: PackageOpen, group: 'Không gian làm việc' },
    { to: '/returns/inspection', label: 'Trạm kiểm đếm', icon: ClipboardCheck, group: 'Không gian làm việc' },
    { to: '/returns/reconcile', label: 'Đối soát giao hoàn', icon: Scale, group: 'Không gian làm việc' },
    { to: '/returns/import', label: 'Nhập dữ liệu', icon: Upload, group: 'Không gian làm việc' },
    { to: '/returns/config', label: 'Cấu hình tình trạng', icon: SlidersHorizontal, group: 'Không gian làm việc' },
    { to: '/returns/guide', label: 'Hướng dẫn sử dụng', icon: BookOpen, group: 'Không gian làm việc' },
    { to: '/returns/aftercare', label: 'Xử lý hậu mãi', icon: HeartHandshake, group: 'Không gian làm việc' },
    { to: '/returns/cases', label: 'Hồ sơ & khiếu nại', icon: Wrench, group: 'Mở rộng của ERP' },
  ],
  production: [
    { to: '/production', label: 'Tổng quan', icon: LayoutDashboard, end: true, group: '00 · Báo cáo tổng quan' },
    { to: '/production/samples', label: 'Hồ sơ mẫu', icon: Shirt, group: '01 · Quản lý sản xuất mẫu' },
    { to: '/production/orders/new', label: 'Lên đơn sản xuất', icon: FilePlus2, group: '02 · Quản lý sản xuất' },
    { to: '/production/orders', label: 'Quản lý đơn sản xuất', icon: ClipboardList, group: '02 · Quản lý sản xuất', also: ['/production/history', '/production/deleted'] },
    { to: '/production/forecast', label: 'Đề xuất lên đơn sản xuất', icon: TrendingUp, group: '02 · Quản lý sản xuất' },
    { to: '/production/receiving', label: 'Nhận số lượng · cộng dồn', icon: PackageCheck, group: '03 · Quản lý chất lượng sản xuất' },
    { to: '/production/qc', label: 'QC đối chiếu mẫu chốt', icon: ClipboardCheck, group: '03 · Quản lý chất lượng sản xuất' },
    { to: '/production/defects', label: 'Danh sách hàng lỗi', icon: Wrench, group: '04 · Quản lý hàng lỗi/hỏng' },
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
    { to: '/bi', label: 'Dashboard tổng quan', icon: LayoutDashboard, end: true, group: 'Theo dõi' },
    { to: '/bi/kpi', label: 'KPI theo phòng ban', icon: Target, group: 'Theo dõi' },
    { to: '/bi/alerts', label: 'Cảnh báo bất thường', icon: BellRing, group: 'Theo dõi' },
    { to: '/bi/audit', label: 'Audit log', icon: ScrollText, group: 'Hệ thống & dữ liệu' },
    { to: '/bi/data', label: 'Import / Export', icon: ArrowLeftRight, group: 'Hệ thống & dữ liệu' },
    { to: '/bi/api', label: 'API / tích hợp', icon: Plug, group: 'Hệ thống & dữ liệu' },
  ],
}

export const MODULE_TITLE: Record<string, string> = {
  wms: 'Kho vận / WMS',
  marketing: 'Marketing / KOC Hub',
  returns: 'Hàng hoàn / Reverse Ops',
  production: 'Quản lý sản xuất',
  bi: 'BI / Dashboard & Quản trị',
}
