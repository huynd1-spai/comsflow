// Marketing / KOC module: API payload types, labels and small helpers. Shapes mirror backend/app/routers/marketing.py and services/marketing*.py.
import { session } from '../lib/api'

export type Tone = 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand'

export const DATA_NOTE = 'Số liệu hiệu quả (lượt xem, đơn, GMV) lấy từ dữ liệu nhập / nhập tay, chỉ tính nội dung đã đăng hoặc đã xác minh. Chưa có kết nối API TikTok.'

// ---------------------------------------------------------------- statuses
export type CampaignStatus = 'draft' | 'active' | 'closed'
export type BookingStatus = 'draft' | 'confirmed' | 'in_progress' | 'delivered' | 'settled' | 'cancelled'
export type ContentStatus = 'planned' | 'posted' | 'verified'
export type ContentType = 'video' | 'live' | 'followup'
export type PayKind = 'fee' | 'commission' | 'bonus' | 'refund'
export type PayStatus = 'pending' | 'paid' | 'cancelled'

export const CAMPAIGN_LABEL: Record<string, string> = { draft: 'Nháp', active: 'Đang chạy', closed: 'Đã đóng' }
export const CAMPAIGN_TONE: Record<string, Tone> = { draft: 'amber', active: 'green', closed: 'gray' }
export const CAMPAIGN_NEXT: Record<CampaignStatus, CampaignStatus[]> = { draft: ['active', 'closed'], active: ['closed'], closed: [] }

export const BOOKING_LABEL: Record<string, string> = {
  draft: 'Nháp', confirmed: 'Đã chốt', in_progress: 'Đang thực hiện', delivered: 'Đã giao', settled: 'Đã tất toán', cancelled: 'Đã hủy',
}
export const BOOKING_TONE: Record<string, Tone> = { draft: 'amber', confirmed: 'blue', in_progress: 'brand', delivered: 'green', settled: 'gray', cancelled: 'red' }
export const BOOKING_NEXT: Record<BookingStatus, BookingStatus[]> = {
  draft: ['confirmed', 'cancelled'], confirmed: ['in_progress', 'draft', 'cancelled'], in_progress: ['delivered', 'cancelled'],
  delivered: ['settled', 'in_progress', 'cancelled'], settled: [], cancelled: [],
}
export const BOOKING_ACTION: Record<string, string> = {
  confirmed: 'Chốt booking', in_progress: 'Bắt đầu thực hiện', delivered: 'Đánh dấu đã giao', settled: 'Tất toán', draft: 'Về Nháp', cancelled: 'Hủy booking',
}
export const BOOKING_LIVE: BookingStatus[] = ['confirmed', 'in_progress', 'delivered']

export const CONTENT_TYPE_LABEL: Record<string, string> = { video: 'Video', live: 'LIVE', followup: 'Follow-up' }
export const CONTENT_LABEL: Record<string, string> = { planned: 'Dự kiến', posted: 'Đã đăng', verified: 'Đã xác minh' }
export const CONTENT_TONE: Record<string, Tone> = { planned: 'gray', posted: 'blue', verified: 'green' }
export const PAY_KIND_LABEL: Record<string, string> = { fee: 'Phí cố định', commission: 'Hoa hồng', bonus: 'Thưởng', refund: 'Hoàn lại' }
export const PAY_LABEL: Record<string, string> = { pending: 'Chờ trả', paid: 'Đã trả', cancelled: 'Đã hủy' }
export const PAY_TONE: Record<string, Tone> = { pending: 'amber', paid: 'green', cancelled: 'gray' }

// ---------------------------------------------------------------- payloads
export interface Account {
  id: string; partner_id: string; partner_name: string | null; partner_code: string | null; platform: string; handle: string; followers: number
  category: string; status: 'active' | 'inactive'; note: string; last_synced_at: string | null; version: number
}
export interface PerfStats { bookings: number; committed: number; total_due: number; paid: number; outstanding: number; gmv: number; orders: number; roi: number | null; content: number }
export interface KocRow {
  id: string; code: string; name: string; phone: string; email: string; status: 'active' | 'inactive'; note: string
  default_commission_percent: number | null; tiktok_handle_in_master: string | null; accounts: Account[]; followers: number; stats: PerfStats
}
export interface AgencyRow {
  id: string; code: string; name: string; phone: string; email: string; status: 'active' | 'inactive'; note: string; bookings: number; kocs: number
  committed: number; total_due: number; paid: number; outstanding: number; gmv: number; orders: number; roi: number | null; open_bookings: number
}
export interface Campaign {
  id: string; code: string; name: string; start_date: string; end_date: string; budget: number; status: CampaignStatus; status_label: string; goal: string
  product_codes: string[]; note: string; version: number
  bookings_count: number; cancelled_bookings: number; committed: number; accrued: number; spent: number; gmv: number; orders: number; roi: number | null
  has_budget: boolean; remaining: number | null; used_pct: number | null; over_committed: boolean; over_spent: boolean; over_budget: boolean
  bookings?: Booking[]; sample_cost?: number
}
export interface Money {
  fixed_fee: number; commission_percent: number; verified_gmv: number; commission_due: number; bonus: number; total_due: number; paid: number; outstanding: number; overpaid: number
}
export interface Deliverables { videos: number; lives: number; followups: number }
export interface Booking {
  id: string; campaign_id: string; campaign_code: string | null; campaign_name: string | null; koc_partner_id: string; koc_code: string | null; koc_name: string | null
  account_id: string | null; handle: string | null; agency_partner_id: string | null; agency_name: string | null; status: BookingStatus; status_label: string
  deliverables: Deliverables; delivered: Deliverables; fixed_fee: number; fee_committed: number; commission_percent: number; booked_at: string; due_date: string | null
  delivered_at: string | null; settled_at: string | null; cancel_reason: string; note: string; version: number; money: Money
  content: { planned: number; posted: number; verified: number; imported: number; counted: { count: number; views: number; likes: number; comments: number; shares: number; orders: number; gmv: number } }
  pending_amount: number; pending_count: number; overdue_count: number; overdue_amount: number; past_due: boolean; samples: number; payments_count: number; content_count: number
}
export interface ContentItem {
  id: string; booking_id: string; type: ContentType; type_label: string; external_id: string | null; url: string; title: string; post_date: string | null
  views: number; likes: number; comments: number; shares: number; orders: number; gmv: number; status: ContentStatus; status_label: string
  source: 'manual' | 'import'; source_label: string; note: string; verified_at: string | null; version: number; engagement: number | null
  koc_partner_id?: string; koc_name?: string | null; campaign_id?: string; campaign_code?: string | null; handle?: string | null; booking_status?: BookingStatus
}
export interface ContentList {
  items: ContentItem[]; totals: Record<'views' | 'likes' | 'comments' | 'shares' | 'orders' | 'gmv', number>; counts: Record<ContentStatus, number>; note: string
}
export interface Payment {
  id: string; booking_id: string; amount: number; kind: PayKind; kind_label: string; due_date: string | null; paid_date: string | null; method: string
  status: PayStatus; reference: string; note: string; reverses_id: string | null; version: number; overdue: boolean; created_at: string
  koc_partner_id?: string; koc_name?: string | null; campaign_id?: string; campaign_code?: string | null; booking_status?: BookingStatus; warnings?: string[]
}
export interface PaymentList { items: Payment[]; totals: { pending: number; paid: number; overdue: number; overdue_count: number } }
export interface BookingDetail { booking: Booking; content: ContentItem[]; payments: Payment[]; samples: SampleLink[]; campaign: Campaign }

export interface ReconcileItem {
  booking_id: string; koc_partner_id: string; koc_name: string | null; handle: string | null; campaign_id: string; campaign_code: string | null; agency_name: string | null
  status: BookingStatus; status_label: string; due_date: string | null; fixed_fee: number; commission_due: number; bonus: number; total_due: number; paid: number
  pending: number; outstanding: number; unscheduled: number; overpaid: number; overdue_count: number; overdue_amount: number; issues: string[]
}
export interface ReconcileTotals { total_due: number; paid: number; pending: number; outstanding: number; overpaid: number; overdue_amount: number; overdue_count: number }
export interface Reconcile {
  items: ReconcileItem[]; totals: ReconcileTotals; notes: string[]
  kocs: ({ koc_partner_id: string; koc_name: string | null; bookings: number } & ReconcileTotals)[]
}

export interface SampleOrder {
  id: string; number: string; date: string; status: string; status_label: string; purpose: string; customer_name: string; qty: number; cogs: number
  missing_cost: boolean; codes: string[]; lines: { product_code: string; variation: string; quantity: number; unit_cost: number | null }[]
}
export interface SampleLink { id: string; booking_id: string; order_id: string; koc_name: string | null; campaign_code: string | null; booking_status: BookingStatus | null; order: SampleOrder | null }
export interface SampleList { items: SampleLink[]; totals: { links: number; qty: number; cogs: number; missing_cost: number }; note: string }

export interface PerfGroup {
  key: string; name: string; bookings: number; committed: number; total_due: number; paid: number; outstanding: number; content: number; imported: number
  spend: number; gmv: number; orders: number; views: number; likes: number; comments: number; shares: number; roi: number | null; cpo: number | null; engagement: number | null
}
export interface Kpis {
  active_campaigns: number; spend: number; gmv: number; orders: number; roi: number | null; cpo: number | null; outstanding_payables: number
  overdue_payments: number; overdue_amount: number; on_time_total: number; on_time: number; on_time_rate: number | null
}
export interface Overview {
  from: string; to: string; kpis: Kpis; top_koc_roi: PerfGroup[]; top_koc_gmv: PerfGroup[]; worst_koc: PerfGroup[]; campaigns: PerfGroup[]; agencies: PerfGroup[]
  trend: { granularity: 'day' | 'month'; points: { label: string; gmv: number; orders: number; views: number; spend: number }[] }
  data_basis: { content_counted: number; from_import: number; manual: number; note: string }
}
export interface BudgetReport {
  from: string; to: string; campaigns: Campaign[]; months: { month: string; budget: number; committed: number; spent: number }[]
  by_agency: { key: string; name: string; committed: number; spent: number }[]; by_koc: { key: string; name: string; committed: number; spent: number }[]
  marketing_cost: { total: number; by_kind: Record<PayKind, number>; hint: string; payments: number }; warnings: string[]; notes: string[]
}

export interface ImportRow { row: number; handle: string; type: string; external_id: string; post_date: string | null; views: number; orders: number; gmv: number; action: string; message: string; booking_id: string | null; campaign_code: string | null }
export interface ImportPlan {
  filename: string; sheet: string | null; header_row: number; columns: Record<string, string>; ignored_headers: string[]; total_rows: number; duplicates_in_file: number
  summary: Record<string, number>; unknown_handles: { handle: string; rows: number }[]; errors: { row: number; handle?: string; message: string }[]; errors_total: number
  rows: ImportRow[]; rows_truncated: number; note: string
}
export interface ImportResult {
  created: number; updated: number; skipped: number; summary: Record<string, number>; accounts_created: string[]; unknown_handles: { handle: string; rows: number }[]; note: string
}
export interface ImportRun { id: string; filename: string; rows_total: number; created: number; updated: number; skipped: number; accounts_created: string[]; created_at: string }

export const IMPORT_ACTION: Record<string, { label: string; tone: Tone }> = {
  create: { label: 'Tạo mới', tone: 'green' }, update: { label: 'Cập nhật', tone: 'blue' }, unchanged: { label: 'Không đổi', tone: 'gray' },
  locked: { label: 'Đã xác minh (giữ nguyên)', tone: 'amber' }, conflict: { label: 'Xung đột KOC', tone: 'red' }, unknown_handle: { label: 'Handle chưa biết', tone: 'amber' },
  no_booking: { label: 'Chưa có booking', tone: 'amber' }, ambiguous: { label: 'Nhiều booking', tone: 'amber' }, closed_booking: { label: 'Booking đã đóng', tone: 'gray' },
  error: { label: 'Lỗi', tone: 'red' },
}

export const FIELD_LABELS: Record<string, string> = {
  handle: 'Tài khoản', external_id: 'ID video', url: 'URL', post_date: 'Ngày đăng', views: 'Lượt xem', likes: 'Thích', comments: 'Bình luận', shares: 'Chia sẻ',
  orders: 'Đơn hàng', gmv: 'GMV', title: 'Tiêu đề', type: 'Loại',
}

// ---------------------------------------------------------------- helpers
/** ROI like "2,31x"; null when it cannot be computed (no spend). */
export const fmtRoi = (v: number | null | undefined): string => (v == null ? '—' : `${v.toFixed(2).replace('.', ',')}x`)
export const onlyDigits = (s: string): string => s.replace(/\D/g, '')
export const toInt = (s: string): number => (s.trim() === '' ? 0 : Number(onlyDigits(s)))
export const strNum = (n: number | null | undefined): string => (n ? String(n) : '')
export const isoToday = (): string => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
export const monthLabel = (m: string): string => { const [y, mo] = m.split('-'); return `${mo}/${y}` }

/** Download a CSV from an authenticated endpoint (the api() helper only parses JSON). */
export async function downloadCsv(path: string, query: Record<string, string | undefined>, filename: string): Promise<void> {
  const url = new URL(`/api${path}`, window.location.origin)
  for (const [k, v] of Object.entries(query)) if (v) url.searchParams.set(k, v)
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  const res = await fetch(url, { headers })
  if (!res.ok) throw new Error(`Không tải được file (lỗi ${res.status}).`)
  const blob = await res.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}
