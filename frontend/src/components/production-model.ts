import { fmtStamp } from '../lib/format'
// Production module: API payload types, labels and small helpers.
// Shapes mirror backend/app/services/production*.py and backend/app/routers/production*.py.

export type Tone = 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand' | 'purple'

export const SIZES = ['S', 'M', 'L', 'XL'] as const
export type Size = (typeof SIZES)[number]
export const STAGES = ['Mở bán', 'Tăng trưởng', 'Giảm sút', 'Xả kho'] as const
export const PRIORITIES = ['THƯỜNG', 'ƯU TIÊN', 'CẤP BÁCH'] as const
export type Priority = (typeof PRIORITIES)[number]
export const PRIORITY_TONE: Record<string, Tone> = { 'THƯỜNG': 'gray', 'ƯU TIÊN': 'brand', 'CẤP BÁCH': 'red' }
export const GOODS_TYPES = ['In', 'Trơn'] as const
export const STATUSES = ['Nháp', 'Đã gửi xưởng', 'Đã xác nhận', 'Đang sản xuất', 'Tạm dừng'] as const
export const FLAG_TONE: Record<string, Tone> = {
  critical: 'red', warning: 'brand', ok: 'green', unknown: 'amber', new: 'blue', clear: 'gray', paused: 'gray', invalid: 'red', retired: 'gray',
}

export interface Permissions { plan: boolean; order: boolean; archive: boolean; receive: boolean; admin: boolean }
export interface Lookups {
  permissions: Permissions; capabilities: string[]; role: string; user_name: string; today: string
  suppliers: { id: string; code: string; name: string }[]
  warehouses: { id: number; code: string; name: string }[]
  products: { code: string; name: string }[]
}

export interface Policy { target_days: number; lead_days: number; safe_days: number; include_lead: boolean; round_to: number; moq: number; window_days: number; version: number }
export interface Forecast {
  sale: number; cover: number | null; effective_days: number; need: number; raw: number; target: number; flag: string; flag_label: string; basis: string
  window: number | 'manual'; window_note: string
}
export interface Variant {
  id: number; product_code: string; name: string; color: string; size: Size; health: string; day1: number; day2: number; abnormal: boolean
  manual_rate: number; pilot_qty: number; stock: number | null; inbound: number; inventory_source: string; inventory_date: string | null
  sales_source: string; version: number
}
export interface PendingSource { order_id: string; code: string; qty: number; eta: string | null; basis: string; counted: boolean; reason: string }
export interface ForecastItem extends Variant {
  forecast: Forecast; priority: Priority; goods_type: string | null; photo_url: string | null; photo_source: string
  valid_pending: number; other_pending: number; pending_sources: PendingSource[]; earliest_eta: string | null; eta_warning: string
  /** order lines / units sold over the last 7 complete days of the imported sales file */
  sold_orders_7d: number; sold_qty_7d: number
  /** workshop sheet: finished goods in the workshop warehouse / semi-finished goods at the sewing houses */
  workshop_finished: number; workshop_semi: number; supply_total: number
}
export interface WorkshopUnmatched {
  kind: 'finished' | 'semi'; code: string; garment: string; raw_code: string; raw_color: string; color_key: string; reason: string
  suggestions: { color_key: string; color: string; score: number }[]; choices: { color_key: string; color: string }[]; sizes: Record<string, number>; qty: number
}
export interface WorkshopSummary {
  config: { sheet_id: string; gid: string; connected: boolean; auto: boolean }
  last_ok: { id: string; at: string; by: string; trigger: string; finished_total: number; semi_total: number; rows: number; issues: { row: number; kind: string; text: string }[] } | null
  last_attempt: { at: string; status: 'ok' | 'failed'; error: string } | null
  matched: { finished: number; semi: number }; unmatched: WorkshopUnmatched[]
}
export interface ForecastTable { policy: Policy; defaults: Omit<Policy, 'version'>; items: ForecastItem[]; today: string; source_note: string; five_day: { complete: boolean; days: string[]; missing: string[] }
  sold_window: { start: string | null; end: string | null; days: number }; workshop: { synced_at: string | null; unmatched: number } }

export interface Totals { placed: number; received: number; pending: number; excess: number; percent: number; delivery_status: string }
export interface LineQuality { accepted: number; pending_qc: number; blocked: number; rework_open: number; rejected: number; legacy_unassessed: number; quality_short: number; accepted_excess: number; assessed: boolean }
export interface OrderLine {
  id: number; variant_id: number; sku: string; color: string; size: string; qty: number; received: number; priority: Priority
  goods_type: string | null; unit_cost: number; photo_url?: string | null; photo_source?: string
  standard?: { version_id: string; label: string; hash: string; sample_id: string; approved: boolean } | null; quality?: LineQuality
}
export interface ReceiptLine { order_line_id: number; variant_id: number; sku: string; color: string; size: string; qty: number; unit_cost: number }
export interface Receipt {
  id: string; number: string; order_id: string; order_code: string; supplier: string; date: string; note: string; actor: string
  draft_id: string | null; total: number; lines: ReceiptLine[]; void: { reason: string; by: string; at: string } | null
  kind?: 'new' | 'replacement'; received_at?: string | null; backdated?: boolean; legacy?: boolean
}
export interface OrderStateSnapshot {
  code: string; supplier: string; delivery: string | null; status: string; cancelled: boolean; requested_by: string; notes: string
  ordered_at: string; lines: OrderLine[]
}
export interface Revision {
  id: number; order_id: string; at: string; actor: string; action: string; reason: string
  before: OrderStateSnapshot | null; after: (OrderStateSnapshot & { receipt?: string }) | null; batch_id: string
}
export interface Order {
  id: string; code: string; ordered_at: string; date: string; supplier: string; delivery: string | null; requested_by: string; notes: string
  status: string; cancelled: boolean; deleted_at: string | null; deleted_reason: string; deleted_by: string; pending_at_deletion: number | null
  version: number; lines: OrderLine[]; totals: Totals; priority: Priority; overdue: boolean
  receipts?: Receipt[]; revisions?: Revision[]; images?: { id: string; name: string; receipt_id: string | null; draft_id: string | null }[]
  legacy: boolean; stage: string; confirmation: null | { by: string; at: string }
  closure: null | { by: string; at: string; reason: string; summary: { exception: boolean; totals: Record<string, number> } }
  quality: LineQuality; schedule?: import('./production-quality-model').Batch[]; schedule_history?: import('./production-quality-model').ScheduleHistoryLine[]
}
export const REVISION_LABEL: Record<string, string> = {
  create: 'Tạo lệnh', edit: 'Sửa lệnh', bulk_status: 'Đổi trạng thái hàng loạt', cancel: 'Hủy phần còn chờ', reopen: 'Khôi phục phần chờ',
  delete: 'Xóa mềm', restore: 'Khôi phục lệnh', receipt: 'Nhận hàng', receipt_void: 'Đảo phiếu nhận',
  confirm: 'Lên chính thức', close: 'Chốt hoàn tất', reopen_closure: 'Mở lại lệnh đã chốt',
}
export interface Activity { id: number; order_id: string; code: string; at: string; actor: string; action: string; reason: string }

/** Cart handed from the forecast page to the order editor ("Lên lệnh nhanh"). Nothing is saved until the person saves the order. */
export interface QuickLine { variant_id: number; sku: string; color: string; size: Size; qty: number; priority: Priority; goods_type: string | null }

export interface SalesVariant {
  sku: string; color: string; size: Size; name: string; qty: number; day1: number; day2: number; q2: number; q7: number; r2: number; r7: number
  signal: string; viral: boolean
}
export interface SalesIssue { date: string; sku: string; color: string; size: string; variation: string; qty: number; kind: string; reason: string }
export interface SalesReport {
  last_date: string | null; last_full_day: string | null; variants: SalesVariant[]; daily: { date: string; sku: string; qty: number }[]
  issues: SalesIssue[]; issue_totals: Record<'combo' | 'unknown' | 'excluded', number>
  imports: { id: string; filename: string; period_start: string; period_end: string; exported_at: string; mode: string; rows: number; skipped: number; by: string; imported_at: string }[]
  source_note: string; coverage_warning: string
  tiktok_ready?: boolean
}
export const KIND_LABEL: Record<string, string> = { single: 'Sản phẩm lẻ', combo: 'Combo', unknown: 'Chưa rõ SKU', excluded: 'Bị loại (hủy/hoàn/size ngừng)' }

export interface IncomingRow {
  id: string; sku: string; color: string; size: Size; qty: number | null; bag: string; bag_group: string | null; line_group: string | null
  variant_id: number | null; order_id: string | null; remember: boolean; mode: 'manual' | 'auto' | 'unmatched'; excess_order_id: string | null
  split_by_standard?: boolean
}
export interface IncomingForm { date: string; note: string; supplier: string; include_drafts: boolean; include_paused: boolean; rows: IncomingRow[]; slip_no?: string; inspectors?: string[]; checked_at?: string | null }
export interface Allocation {
  row_id: string; order_id: string; code: string; supplier: string; sku: string; color: string; size: string; qty: number
  pending_before: number; pending_after: number; excess: number; standard?: string; standard_label?: string
}
export interface Unallocated { row_id: string; sku: string; color: string; size: string; qty: number; reason: string; can_record_unmatched: boolean }
export interface AllocationPlan {
  id?: string; allocations: Allocation[]; unallocated: Unallocated[]
  balances: { variant_id: number; sku: string; color: string; size: string; pending_before: number; received_now: number; pending_after: number }[]
  orders: { id: string; version: number }[]; entered: number; allocated: number; remaining: number; excess: number
  pending_before: number; pending_after: number
}
export interface DraftSummary { id: string; state: 'draft' | 'confirmed'; version: number; updated_at: string; by: string; rows: number; date: string; supplier: string; received: number | null }
export interface DraftDetail extends DraftSummary {
  form: IncomingForm
  result: null | { received: number; matched_received: number; unmatched_received: number; receipts: { order_id: string; code: string; number: string; received: number }[]; unmatched_items: { sku: string; color: string; size: string; qty: number; bag: string }[]; allocation?: AllocationPlan }
  images: { id: string; name: string; mime: string }[]
  json_source: null | { document_id: string; original_total: number; document: Record<string, string>; notes: string[] }
}

export interface Profile {
  product_code: string; name: string; goods_type: string | null; image_url: string | null; image_name: string; version: number
  colors: { key: string; color: string; sizes: string[]; image_url: string | null; image_name: string; version: number }[]
}

export interface StockLevel { product_code: string; name: string; on_hand: number; in_master: boolean }
export interface StockMovement {
  id: number; product_code: string; variation: string; warehouse_id: number | null; qty: number; reason: string
  ref_type: string; ref_id: string; unit_cost: number | null; note: string; at: string
}
export const REASON_LABEL: Record<string, string> = {
  receipt: 'Nhập kho', production_in: 'Nhập từ sản xuất', return_restock: 'Hoàn nhập kho', sale: 'Xuất bán', adjust: 'Điều chỉnh',
  transfer_in: 'Chuyển kho (vào)', transfer_out: 'Chuyển kho (ra)', scrap: 'Hủy hàng',
}

export const fmtDec = (v: number | null | undefined, digits = 1): string =>
  v == null || Number.isNaN(v) ? '—' : String(Number(v.toFixed(digits))).replace('.', ',')
export const fmtDateTime = fmtStamp
/** Same accent-insensitive search the server uses. */
export const searchable = (v: string): string => v.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase().trim()
export const matches = (text: string, query: string): boolean => {
  const hay = searchable(text)
  return searchable(query).split(/\s+/).every((w) => hay.includes(w))
}
export const newId = (): string =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(16).slice(2)}`
