// Production module (Quản lý sản xuất): API payload types, labels and small helpers.
// Shapes mirror backend/app/services/production*.py and backend/app/routers/production.py.

export type Tone = 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand'

export type OrderStatus = 'draft' | 'issued' | 'in_production' | 'partially_received' | 'received' | 'closed' | 'cancelled'
export const ORDER_STATUS_LABEL: Record<OrderStatus, string> = {
  draft: 'Nháp', issued: 'Đã phát hành', in_production: 'Đang sản xuất', partially_received: 'Nhận một phần', received: 'Đã nhận đủ', closed: 'Đã đóng', cancelled: 'Đã hủy',
}
export const ORDER_STATUS_TONE: Record<OrderStatus, Tone> = {
  draft: 'amber', issued: 'blue', in_production: 'brand', partially_received: 'brand', received: 'green', closed: 'gray', cancelled: 'gray',
}
export const ORDER_STATUSES = Object.keys(ORDER_STATUS_LABEL) as OrderStatus[]

export type ForecastStatus = 'ok' | 'low' | 'stockout-risk' | 'overstock'
export const FORECAST_LABEL: Record<ForecastStatus, string> = { ok: 'Ổn định', low: 'Sắp hết', 'stockout-risk': 'Nguy cơ hết hàng', overstock: 'Tồn dư' }
export const FORECAST_TONE: Record<ForecastStatus, Tone> = { ok: 'green', low: 'amber', 'stockout-risk': 'red', overstock: 'blue' }

export type Window = 'blend' | '7' | '14' | '30'
export const WINDOW_LABEL: Record<Window, string> = { blend: 'Pha trộn 7/14/30 ngày', '7': '7 ngày gần nhất', '14': '14 ngày gần nhất', '30': '30 ngày gần nhất' }

export const CHANNEL_LABEL: Record<string, string> = { tiktok: 'TikTok Shop', shopee: 'Shopee', retail: 'Bán lẻ', wholesale: 'Đơn sỉ', internal: 'Nội bộ' }

export interface Supplier { id: string; code: string; name: string }
export interface WarehouseRef { id: number; code: string; name: string }
export interface Lookups {
  suppliers: Supplier[]
  warehouses: WarehouseRef[]
  products: { code: string; name: string }[]
  params: { receipt_tolerance_pct: number; forecast_window: Window }
  statuses: Record<string, string>
}

export interface ForecastItem {
  product_code: string; name: string; in_master: boolean; configured: boolean; active: boolean; auto_enabled: boolean
  supplier_id: string | null; supplier_name: string | null; planned_unit_cost: number | null
  on_hand: number; incoming: number; draft_qty: number
  velocity: { v7: number; v14: number; v30: number; units7: number; units14: number; units30: number; used: number; window: string }
  trend_pct: number | null; days_of_cover: number | null; reorder_point: number; raw_need: number
  suggested_qty: number; suggested_after_drafts: number; est_value: number | null
  status: ForecastStatus; status_label: string
  settings: { lead_time_days: number; safety_stock_units: number; target_cover_days: number; moq: number; batch_size: number }
  explain: string[]
}
export interface Forecast {
  as_of: string; window: string; last_sale_date: string | null
  counts: Record<ForecastStatus, number>; to_produce: number; items: ForecastItem[]; notes: string[]
}

export interface OrderLine {
  id: number; product_code: string; variation: string; qty_ordered: number; qty_received: number; qty_rejected: number
  qty_remaining: number; unit_cost: number; amount: number; note: string
}
export interface OrderEvent { id: number; at: string; action: string; data: Record<string, unknown>; user_id: string | null }
export interface ProductionOrder {
  id: string; number: string; status: OrderStatus; status_label: string; source: string
  supplier_partner_id: string | null; supplier_name: string | null; supplier_code: string | null
  warehouse_id: number | null; warehouse_name: string | null
  planned_start: string | null; due_date: string | null; issued_on: string | null; completed_on: string | null
  note: string; version: number; created_at: string; updated_at: string
  qty_ordered: number; qty_received: number; totals: { ordered: number; received: number; expected: number }
  overdue: boolean; days_overdue: number; editable: boolean; can_amend: boolean; can_receive: boolean; next_statuses: OrderStatus[]
  lines: OrderLine[]; events?: OrderEvent[]; receipts?: Receipt[]
}
export interface OrderList { total: number; open_value: number; items: ProductionOrder[] }
export interface OrderInput {
  supplier_partner_id: string | null; warehouse_id: number | null; planned_start: string | null; due_date: string | null; note: string
  lines: { product_code: string; variation: string; qty_ordered: number; unit_cost: number; note: string }[]; version?: number
}

export interface ReceiptLine {
  id: number; order_line_id: number | null; product_code: string; variation: string; qty_received: number; qty_rejected: number
  unit_cost: number; amount: number; over_receipt: boolean; note: string
}
export interface Receipt {
  id: string; number: string; status: 'posted' | 'void'; production_order_id: string | null; order_number: string | null
  warehouse_id: number | null; warehouse_name: string | null; received_at: string; received_by: string | null; note: string
  voided_at: string | null; void_reason: string; qty_received: number; qty_rejected: number; value: number; has_over_receipt: boolean; lines: ReceiptLine[]
}
export interface CostSuggestion {
  product_code: string; name: string; received_qty: number; costed_qty: number; avg_received_cost: number | null; last_received_cost: number | null
  planned_unit_cost: number | null; finance_cost: number | null; finance_kind: 'unit' | 'structure' | null
  finance_variants: { name: string; amount: number | null }[]; diff: number | null; diff_pct: number | null
}
export interface CostSuggestions { finance_visible: boolean; link: string; note: string; items: CostSuggestion[] }

export interface AutoCandidates { as_of: string; window: string; last_sale_date: string | null; items: (ForecastItem & { covered: boolean })[]; notes: string[] }
export interface ReorderRun {
  id: number; at: string; run_by: string | null; params: Record<string, string>; candidates: number
  created_orders: { id: string; number: string; supplier: string | null; lines: { product_code: string; qty: number }[] }[]
  skipped: { product_code: string; reason: string }[]
}
export interface AutoRunResult { run: ReorderRun; orders: ProductionOrder[] }

export interface DeliveryStats {
  orders_completed: number; on_time: number; on_time_rate: number | null; avg_delay_days: number | null; avg_days_vs_due: number | null
  fill_rate: number | null; overdue_open: number
}
export interface History {
  from: string; to: string; overall: DeliveryStats; note: string
  suppliers: (DeliveryStats & { supplier_id: string | null; supplier_name: string; orders_open: number })[]
  overdue: { id: string; number: string; supplier_name: string | null; due_date: string; days_overdue: number; status: OrderStatus; status_label: string; qty_remaining: number; value_remaining: number }[]
  timeline: { at: string; type: 'order' | 'receipt'; action: string; number: string; ref_id: string; supplier_name: string | null; data: Record<string, unknown> }[]
}

export interface AnalysisProduct {
  product_code: string; name: string; units: number; share: number; abc: 'A' | 'B' | 'C'; velocity_period: number
  v7: number; v14: number; v30: number; trend_pct: number | null; channels: Record<string, number>
  on_hand: number; sell_through: number | null; days_of_cover: number | null
}
export interface Analysis {
  from: string; to: string; as_of: string; total_units: number; products: AnalysisProduct[]
  days: { date: string; units: number }[]; weeks: { week: string; units: number }[]
  channels: { channel: string; units: number; share: number }[]; abc_counts: Record<'A' | 'B' | 'C', number>
  source_note: string; velocity_note: string
}

export interface SettingRow {
  product_code: string; name: string; in_master: boolean; configured: boolean
  lead_time_days: number; safety_stock_units: number; target_cover_days: number; moq: number; batch_size: number
  default_supplier_partner_id: string | null; default_supplier_name: string | null; planned_unit_cost: number | null
  auto_enabled: boolean; active: boolean; version: number | null
}
export interface SettingsPayload { defaults: Record<string, number>; limits: Record<string, [number, number]>; items: SettingRow[] }
export interface ImportPreview {
  committed: boolean; errors: string[]
  summary: { rows: number; valid: number; invalid: number; create: number; update: number }
  rows: { row: number; product_code: string; action: 'create' | 'update'; errors: string[]; data: Record<string, unknown> }[]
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

export const EVENT_LABEL: Record<string, string> = {
  create: 'Tạo lệnh', edit: 'Sửa nội dung', status: 'Đổi trạng thái', amend: 'Điều chỉnh hạn giao / ghi chú', receipt: 'Nhập hàng', receipt_void: 'Hủy phiếu nhập',
}

export const fmtDec = (v: number | null | undefined, digits = 1): string =>
  v == null || Number.isNaN(v) ? '—' : v.toFixed(digits).replace('.', ',')
export const fmtTrend = (v: number | null | undefined): string => (v == null ? 'mới' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(0)}%`)
export const fmtDateTime = (iso: string | null | undefined): string => {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('vi-VN')
}
