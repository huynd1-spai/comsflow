// Reference-flow payload types and labels (KOC hub, affiliate reports, samples, cost reports, tasks, SKU families).
// Shapes mirror backend/app/routers/marketing_reference.py and services/marketing_*.py.
import { fmtNum, fmtVnd } from '../lib/format'
import { downloadCsv, type Account, type Booking, type ContentItem, type Tone } from './marketing-model'

/** Any authenticated file download (CSV or XLSX). */
export const downloadFile = downloadCsv

export const SOURCE_LABEL: Record<string, string> = { SHOP: 'Shop booking', AGENCY: 'Agency booking', ORGANIC: 'Organic / Chưa rõ', UNALLOCATED: 'Chưa phân bổ' }
export const SOURCE_TONE: Record<string, Tone> = { SHOP: 'brand', AGENCY: 'blue', ORGANIC: 'gray', UNALLOCATED: 'amber' }
export const CRM_STATUSES = ['Mới', 'Đang liên hệ', 'Đang hợp tác', 'Tạm dừng']
export const AGENCY_STATUSES = ['Đang hợp tác', 'Đàm phán', 'Ngừng hợp tác']
export const SAMPLE_STATUSES = ['Chờ duyệt', 'Đã duyệt', 'Chờ lấy hàng', 'Đang đóng gói', 'Đã xuất kho', 'Đang vận chuyển', 'Đã giao thành công', 'Giao thất bại', 'Hoàn hàng', 'Đã hủy']
export const sampleTone = (s: string): Tone => (s === 'Đã giao thành công' ? 'green' : s === 'Giao thất bại' || s === 'Hoàn hàng' ? 'red' : s === 'Đã hủy' ? 'gray' : s === 'Đã xuất kho' || s === 'Đang vận chuyển' ? 'blue' : 'amber')
export const TASK_TYPE_LABEL: Record<string, string> = { video: 'Video TikTok', live: 'Livestream', followup: 'Follow-up' }
export const LIFECYCLES = ['Mở bán', 'Tăng trưởng', 'Duy trì/giảm sút', 'Xả kho']
export const GMV_MODES = [
  { key: 'historical', label: 'Theo booking trong kỳ' }, { key: 'current', label: 'Theo phân loại hiện tại' }, { key: 'attribution', label: 'Theo attribution đã duyệt' },
]

/** Missing data is shown as such, never as 0. */
export const vndOr = (v: number | null | undefined, empty = 'Chưa có'): string => (v == null ? empty : fmtVnd(v))
export const numOr = (v: number | null | undefined, empty = 'Chưa có'): string => (v == null ? empty : fmtNum(v))
export const ratioX = (v: number | null | undefined): string => (v == null ? '—' : `${v.toFixed(2).replace('.', ',')}x`)
export const shortVnd = (v: number): string => (Math.abs(v) >= 1e9 ? `${(v / 1e9).toFixed(1)} tỷ` : Math.abs(v) >= 1e6 ? `${Math.round(v / 1e6)} tr` : fmtNum(v))

export const CHANNEL_FIELDS = [
  ['channel_gmv_30d', 'GMV toàn kênh 30 ngày'], ['channel_orders_30d', 'Số đơn toàn kênh 30 ngày'], ['channel_live_gmv_30d', 'GMV LIVE toàn kênh'],
  ['channel_video_gmv_30d', 'GMV Video toàn kênh'], ['channel_card_gmv_30d', 'GMV thẻ sản phẩm toàn kênh'],
] as const
export type ChannelKey = (typeof CHANNEL_FIELDS)[number][0]

export interface KocProfile extends Record<ChannelKey, number | null> {
  id: string; code: string; name: string; username: string; phone: string; email: string; notes: string; status: 'active' | 'inactive'; has_profile: boolean; version: number
  source_type: 'SHOP' | 'AGENCY' | 'ORGANIC'; source_label: string; agency_partner_id: string | null; agency_name: string | null; owner_name: string; crm_status: string
  followers: number | null; city: string; contact_name: string; tiktok_url: string; channel_metrics_as_of: string | null; channel_period: { from: string; to: string } | null
  channel_metrics_source_url: string; accounts: Account[]
}
export interface HubRow extends KocProfile { affiliate_gmv: number | null; affiliate_orders: number | null; group: string | null; period_cost: number; gmv_per_cost: number | null }
export interface Batch {
  id: string; filename: string; shop_id: number | null; shop_name: string; shop_key: string; start_date: string; end_date: string; status: 'active' | 'superseded' | 'rolled_back'
  row_count: number; gmv: number; live_gmv: number; video_gmv: number; card_gmv: number; orders: number; units: number; commission: number; refund: number; completed_at: string
}
export const batchLabel = (b: Batch): string => `${b.shop_name} · ${b.start_date.split('-').reverse().join('/')} – ${b.end_date.split('-').reverse().join('/')}`
export interface HubPage {
  items: HubRow[]; matching: number; total: number; page: number; pages: number; page_size: number; counts: Record<string, number>; owners: string[]
  agencies: { id: string; name: string }[]; selection: { id: string; version: number }[]; batch: Batch | null; crm_statuses: string[]; bulk_limit: number
}

export interface SampleItem { sku_code: string; product_code: string; color: string; size: string; qty: number; unit_cost: number | null; cost_origin: string }
export interface SampleRow {
  id: string; code: string; koc_id: string; koc_partner_id: string; koc_name: string | null; username: string; city: string; owner: string; booking_id: string | null; booking_label?: string | null
  order_id: string | null; origin: string; source_type: string; agency_partner_id: string | null; agency_name: string; status: string; warehouse_id: number | null; carrier: string; tracking: string
  created_date: string; ship_date: string | null; delivered_date: string | null; ship_cost: number; packing_cost: number; other_cost: number; phone: string; address: string; notes: string; version: number
  items: SampleItem[]; units: number; goods_cost: number; total_cost: number; missing_cost?: boolean
  order?: { id: string; number: string; status: string; status_label: string } | null; warnings?: string[]
}
export interface SampleListData { items: SampleRow[]; totals: { samples: number; qty: number; goods_cost: number; total_cost: number; missing_cost: number; cancelled: number }; legacy_pending: number }
export interface ReportKoc { koc_id: string; name: string; username: string; source: string; agency: string; owner: string; orders: number; units: number; goods_cost: number; ship_cost: number; extra_cost: number; fee: number; total: number }
export interface SampleReport {
  rows: SampleRow[]; total_samples: number; excluded_cancelled: number; excluded_no_date: number; missing_date: number; missing_cost_orders: number; fee_mode: 'all-bookings' | 'linked-only'
  unlinked_fee: number; unlinked_bookings: number; unallocated_fee: number
  kpis: { total: number; goods_cost: number; ship_cost: number; extra_cost: number; booking_fee: number; agency_fee: number; units: number; orders: number; kocs: number; avg_per_order: number; avg_per_koc: number; paid: number }
  kocs: ReportKoc[]; skus: { sku: string; qty: number; cost: number; orders: number }[]; timeline: { key: string; orders: number; units: number; total: number }[]; grouping: string
  cities: { name: string; count: number }[]; options: { owners: string[]; carriers: string[]; skus: string[]; agencies: { id: string; name: string }[]; statuses: string[] }
  from: string | null; to: string | null; notes: string[]
}

export interface GmvGroup {
  group: string; label: string; gmv: number | null; live_gmv: number | null; video_gmv: number | null; card_gmv: number | null; orders: number | null; units: number | null; commission: number | null
  creators_with_data: number | null; creators_with_gmv: number | null
}
export interface CompareGroup extends GmvGroup {
  sample_count: number; sample_qty: number; sample_cost: number; ship_cost: number; extra_cost: number; booking_fees: number; agency_fees: number; cost: number; paid: number
  gmv_per_cost: number | null; cost_per_1000_gmv: number | null
}
export interface Comparison { mode: string; batch: Batch | null; batches: Batch[]; overlaps: Batch[]; matched_kocs: number; groups: CompareGroup[]; notes: string[] }
export interface KocMetric { koc_id: string; name: string; username: string; group: string; usernames: string[]; gmv: number; live_gmv: number; video_gmv: number; card_gmv: number; orders: number; units: number; commission: number; refund: number }
export interface HubOverview {
  counts: { kocs: number; shop: number; agency: number; sample_orders: number }; batch: Batch | null; batches: Batch[]; mode: string
  affiliate: { gmv: number; orders: number; matched_kocs: number } | null; groups: GmvGroup[]; top: KocMetric[]; recent_samples: SampleRow[]
  quality: { unmatched: number; overlaps: Batch[]; samples_missing_cost: number }; note: string
}

export interface Task {
  id: string; koc_partner_id: string | null; koc_name: string | null; booking_id: string | null; booking_label: string | null; type: string; type_label: string; title: string
  deadline: string | null; posted_date: string | null; url: string; status: string; owner_name: string; views: number | null; notes: string; version: number; overdue: boolean
}
export interface TaskList { items: Task[]; total: number; overdue: number; counts: Record<string, number>; statuses: string[]; owners: string[] }

export interface HistoryEntry { id: number; at: string; action: string; actor: string; data: Record<string, unknown> }
export interface Koc360 {
  profile: KocProfile
  cards: { sample_orders: number; units: number; coop_cost: number; fee_cost: number; sample_cost: number; paid: number; channel_gmv_30d: number | null; affiliate_gmv: number | null }
  affiliate: { batch: Batch | null; metric: KocMetric | null; note: string; batches: Batch[] }
  bookings: Booking[]; samples: SampleRow[]; tasks: Task[]; videos: ContentItem[]; history: HistoryEntry[]
}

export interface Variant { sku_code: string; variation: string; color: string; size: string; unit_cost: number | null; cost_origin: string; override_cost: number | null; lifecycle: string; status: string; version: number }
export interface Family { product_id: string; code: string; name: string; notes: string; colors: string[]; sizes: string[]; variants: Variant[] }

const ACTION_LABEL: Record<string, string> = {
  'marketing.koc.create': 'Tạo hồ sơ', 'marketing.koc.update': 'Sửa hồ sơ', 'marketing.koc.bulk_update': 'Sửa hàng loạt', 'marketing.koc.import': 'Nhập từ Excel',
  'marketing.account.create': 'Thêm tài khoản', 'marketing.account.update': 'Sửa tài khoản', 'marketing.account.delete': 'Xóa tài khoản', 'marketing.match.decide': 'Đối soát username', 'marketing.match.remove': 'Bỏ đối soát',
  'marketing.booking.create': 'Tạo booking', 'marketing.booking.update': 'Sửa booking', 'marketing.booking.status': 'Đổi trạng thái booking', 'marketing.booking.delete': 'Xóa booking',
  'marketing.sample.create': 'Tạo đơn mẫu', 'marketing.sample.update': 'Sửa đơn mẫu', 'marketing.sample.status': 'Đổi trạng thái đơn mẫu', 'marketing.sample.archive': 'Lưu trữ đơn mẫu', 'marketing.sample.link': 'Gắn đơn nội bộ', 'marketing.sample.adopt': 'Chuyển liên kết cũ',
  'marketing.task.create': 'Tạo công việc', 'marketing.task.update': 'Sửa công việc', 'marketing.task.archive': 'Lưu trữ công việc',
  'marketing.content.create': 'Thêm số liệu video', 'marketing.payment.create': 'Ghi khoản thanh toán', 'marketing.payment.pay': 'Trả tiền', 'marketing.payment.reverse': 'Hoàn lại',
}
export const actionLabel = (a: string): string => ACTION_LABEL[a] ?? a

/** One short line describing what an audit entry changed. */
export function historyDetail(h: HistoryEntry): string {
  const d = h.data
  const changes = d.changes as Record<string, [unknown, unknown]> | undefined
  const show = (v: unknown) => (v == null || v === '' ? 'trống' : String(v))
  if (changes && Object.keys(changes).length) return Object.entries(changes).map(([k, [a, b]]) => `${k}: ${show(a)} → ${show(b)}`).join('; ')
  const parts = [d.code, d.title, d.username && `@${String(d.username)}`, d.handle && `@${String(d.handle)}`, d.from !== undefined && `${show(d.from)} → ${show(d.to)}`, d.file && `file ${String(d.file)}`, typeof d.amount === 'number' && fmtVnd(d.amount)]
  return parts.filter(Boolean).join(' · ')
}
