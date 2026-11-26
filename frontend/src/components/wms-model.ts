import { get } from '../lib/api'

export type ShipmentStatus = 'created' | 'scanned' | 'handed_over' | 'cancelled'
export type ShipmentState = ShipmentStatus | 'blocked' | 'review' | 'awaiting_handover'
export type ScanResult = 'ok' | 'ok_new' | 'duplicate' | 'pending' | 'cancelled' | 'blocked' | 'warehouse_mismatch' | 'carrier_mismatch' | 'invalid' | 'rejected' | 'not_found'

export const STATUS_NAME: Record<ShipmentStatus, string> = {
  created: 'Chờ quét', scanned: 'Đã tít đơn', handed_over: 'Đã bàn giao', cancelled: 'Đã hủy',
}
export const STATE_NAME: Record<ShipmentState, string> = { ...STATUS_NAME, blocked: 'Chặn xuất kho', review: 'Cần kiểm tra', awaiting_handover: 'Chờ bàn giao' }
export const STATE_TONE: Record<ShipmentState, 'gray' | 'amber' | 'green' | 'red' | 'blue'> = {
  created: 'gray', scanned: 'amber', awaiting_handover: 'blue', handed_over: 'green', cancelled: 'red', blocked: 'red', review: 'amber',
}
export const STATUS_ORDER: ShipmentStatus[] = ['created', 'scanned', 'handed_over', 'cancelled']
/** Values accepted by the ``status`` filter of /wms/shipments. */
export const STATUS_FILTERS: { id: string; name: string }[] = [
  { id: 'unscanned', name: 'Chưa tít' }, { id: 'waiting', name: 'Đã tít, chờ bàn giao' }, { id: 'handed_over', name: 'Đã bàn giao' },
  { id: 'exceptions', name: 'Ngoại lệ (hủy / chặn / cần kiểm tra)' }, { id: 'blocked', name: 'Chặn xuất kho' }, { id: 'review', name: 'Cần kiểm tra' },
  { id: 'cancelled', name: 'Đã hủy' }, { id: 'awaiting_handover', name: 'Đang trong phiếu nháp' },
]
export const RESULT_NAME: Record<ScanResult, string> = {
  ok: 'Thành công', ok_new: 'Quét mới (dữ liệu cũ)', duplicate: 'Quét trùng', pending: 'Chờ đối soát', cancelled: 'Đơn đã hủy', blocked: 'Đang chặn',
  warehouse_mismatch: 'Sai kho', carrier_mismatch: 'Sai hãng', invalid: 'Mã không hợp lệ', rejected: 'Bị từ chối', not_found: 'Không thấy',
}
export const resultTone = (r: ScanResult): 'green' | 'amber' | 'blue' | 'red' =>
  r === 'ok' || r === 'ok_new' ? 'green' : r === 'duplicate' ? 'amber' : r === 'pending' ? 'blue' : 'red'
export const HANDOVER_NAME: Record<string, string> = { open: 'Đang mở', confirmed: 'Đã xác nhận', cancelled: 'Đã hủy' }
export const ORDER_CHANNELS: { id: string; name: string }[] = [
  { id: 'tiktok', name: 'TikTok Shop' }, { id: 'shopee', name: 'Shopee' }, { id: 'lazada', name: 'Lazada' }, { id: 'retail', name: 'Bán lẻ' },
  { id: 'wholesale', name: 'Đơn sỉ' }, { id: 'internal', name: 'Đơn nội bộ' }, { id: 'other', name: 'Khác' },
]
export const CHANNEL_LABEL: Record<string, string> = Object.fromEntries(ORDER_CHANNELS.map((c) => [c.id, c.name]))

export interface Shipment {
  id: string
  tracking_code: string
  carrier_id: string | null
  carrier_name: string
  order_channel: string
  shop: string
  order_ref: string
  order_number: string
  warehouse_id: number | null
  warehouse_name: string | null
  status: ShipmentStatus
  status_label: string
  state: ShipmentState
  state_label: string
  hold: '' | 'blocked' | 'review'
  hold_reason: string
  source: 'manual' | 'import' | 'pdf' | 'file'
  unlinked: boolean
  ship_date: string | null
  scanned_at: string | null
  scanned_by_name: string
  staff_id: string | null
  shift_name: string | null
  handover_id: string | null
  handover_number: string | null
  handed_over_at: string | null
  handed_over_by_name: string
  note: string
  version: number
  created_at: string | null
  age_hours?: number | null
}
export interface OrderItem { sku: string; name: string; color: string; size: string; quantity: number }
export interface ScanLogEntry {
  id: number; code: string; result: ScanResult; original_result: ScanResult; reconciled: boolean; message: string; method: string; at: string | null
  by: string; shift: string | null; warehouse_name: string | null; shipment_id: string | null; carrier_name: string; order_channel: string; order_number: string
}
export interface ShipmentDetail extends Shipment { scan_logs: ScanLogEntry[]; items: OrderItem[] }
export interface ShipmentsPage { total: number; by_status: Partial<Record<ShipmentStatus, number>>; items: Shipment[] }

export interface Warehouse { id: number; code: string; name: string }
export interface Carrier { id: string; code: string; name: string; status: string; tracking_prefixes: string[] }

export interface ResultCounts { ok: number; duplicate: number; pending: number; rejected: number; accepted: number; total: number }
export interface Counters { date: string; today: ResultCounts; mine: ResultCounts }
export interface ActiveShift { id: string; name: string; warehouse_id: number | null; starts_at: string; ends_at: string }
export interface ScanContext extends Counters {
  staff: { id: string; code: string; name: string } | null
  shifts: ActiveShift[]
  can_start_shift: boolean
  user: { id: string; name: string }
}
export interface ScanResponse {
  result: ScanResult
  message: string
  code: string
  pending: boolean
  reconciled?: boolean
  replayed: boolean
  first_scan: { scanned_at: string | null; by: string; shift: string | null; status: string; handover_number: string | null } | null
  hint: { carrier_name: string; source: 'prefix' | 'format' } | null
  shipment: (Shipment & { items: OrderItem[] }) | null
  log_id: number
  at: string
  shift: string
  employee: string
  counters: Counters
}
export type HandoverStatus = 'open' | 'confirmed' | 'cancelled'
export interface Handover {
  id: string
  number: string
  carrier_id: string | null
  carrier_name: string
  warehouse_id: number | null
  warehouse_name: string | null
  status: HandoverStatus
  expected_count: number
  carrier_count: number | null
  discrepancy: number | null
  note: string
  confirm_note: string
  cancel_reason: string
  confirmed_by_name: string
  confirmed_at: string | null
  created_by_name: string
  created_at: string | null
  version: number
  shipments?: Shipment[]
}
export interface HandoverScanResponse { result: 'ok' | 'duplicate' | 'rejected' | 'not_found'; message: string; code: string; shipment: Shipment | null; handover: Handover }

export interface ImportRow { row: number; code: string; order: string; carrier: string; date: string; action: 'create' | 'update' | 'skip' | 'error'; message: string }
export interface ImportResult {
  dry_run: boolean; filename: string; total_rows: number; created: number; updated: number; skipped: number
  error_count: number; errors: { row: number; code: string; message: string }[]; warnings: string[]; preview: ImportRow[]
  pending_prescans: number; reconciled_scans?: number; reconciled_duplicates?: number
}

export interface ReconcileSummary {
  orders_expected: number; orders_shipped: number; orders_unshipped: number; orders_unshipped_over_48h: number; ship_rate: number
  scanned_in_period: number; handed_over_in_period: number; handover_rate: number; unmatched_scans: number; unmatched_rate: number
  stale_count: number; stale_hours: number; handovers_with_discrepancy: number; discrepancy_parcels: number; discrepancy_net: number
  scan_attempts: number; duplicate_scans: number; duplicate_rate: number
  pending_scans: number; pending_codes: number; pending_stale_codes: number
}
export interface UnshippedOrder {
  channel: string; ref: string; number: string; date: string; customer: string; qty: number; status: string
  age_hours: number; has_pending_shipment: boolean; shipment_codes: string[]
}
export interface ReconcileData {
  from: string; to: string; generated_at: string; summary: ReconcileSummary
  unshipped_orders: UnshippedOrder[]; unshipped_total: number
  unmatched_shipments: Shipment[]; unmatched_total: number
  stale_shipments: Shipment[]; stale_total: number
  discrepancy_handovers: Handover[]
  duplicate_scans: { code: string; count: number; first_at: string | null; last_at: string | null }[]
  notes: string[]
}

export interface Bucket { accepted: number; duplicate: number; pending: number; rejected: number; total: number }
export interface StatsData {
  from: string; to: string
  totals: Bucket & { duplicate_rate: number; scanned_parcels: number; unlinked_parcels: number; unmatched_rate: number }
  per_day: ({ date: string } & Bucket)[]
  per_staff: ({ name: string } & Bucket)[]
  per_shift: ({ name: string } & Bucket)[]
  per_warehouse: ({ name: string } & Bucket)[]
  per_carrier: { name: string; scanned: number; handed_over: number; backlog: number }[]
  handovers: { count: number; expected: number; carrier_count: number; discrepancy_net: number; discrepancy_abs: number; with_discrepancy: number }
  avg_hours_scan_to_handover: number | null
  slow_carriers: { name: string; backlog: number; oldest_hours: number | null; avg_hours: number | null }[]
  notes: string[]
}

export interface Staff { id: string; code: string; name: string; phone: string; user_id: string | null; user_email: string | null; status: 'active' | 'inactive'; version: number }
export interface Shift { id: string; name: string; start_time: string; end_time: string; overnight: boolean; status: 'active' | 'inactive'; version: number }
export interface Assignment { id: string; date: string; staff_id: string; staff_name: string; shift_id: string; shift_name: string; warehouse_id: number | null }
export interface Member { id: string; email: string; name: string; role: string }

// ---------------------------------------------------------------- outbound dashboard, source files, exceptions

export interface DueTotals {
  total: number; eligible: number; scanned: number; unscanned: number; waiting: number; handed: number; exceptions: number
  scan_rate: number | null; handover_rate: number | null
}
export type DueGroup = DueTotals & { name: string }
export interface DashboardData {
  from: string; to: string; totals: DueTotals
  attempts: { success: number; duplicate: number; pending: number; error: number }
  channels: DueGroup[]; carriers: DueGroup[]
  staff: { name: string; success: number; duplicate: number; pending: number; error: number; first: string | null; last: string | null }[]
  hours: { hour: string; scanned: number }[]
  days: { date: string; expected: number; scanned: number }[]
}

export interface ManifestHeader {
  id: string; filename: string; warehouse_id: number | null; warehouse_name: string | null; carrier_name: string; order_channel: string; shop: string
  due_date: string; page_count: number; duplicate_pages: number; continuation_pages: number; expected: number; orders: number; by: string
  created_at: string | null; archived_at: string | null; archive_reason: string; archived_by: string
}
export type ManifestRow = Shipment & { order_id: string; pages: number[]; context_changed: boolean; scanned_before_import: boolean; handed_before_import: boolean }
export interface ManifestReport {
  manifest: ManifestHeader; rows: ManifestRow[]
  totals: {
    expected: number; orders: number; scanned: number; unscanned: number; handed: number; not_handed: number; exceptions: number
    scanned_before_import: number; handed_before_import: number; scan_complete: boolean; complete: boolean
  }
}
export interface PdfPreview {
  filename: string; hash: string; page_count: number; shipments: number; orders: number; duplicate_pages: number; continuation_pages: number
  carriers: string[]; channels: string[]; channel: string | null; carrier_name: string | null; error_count: number
  errors: { page: number; message: string }[]; conflicts: { tracking_code: string; page: number; message: string }[]
  existing: number; already_scanned: number; pending_prescans: number; can_commit: boolean
  existing_manifest: { id: string; archived: boolean; same_context: boolean } | null
}
export interface PdfSaved { id: string; reused: boolean; total: number; new_shipments: number; reconciled_scans: number; reconciled_duplicates: number }

export interface OrdersPreview {
  dry_run: boolean; headers: string[]; mapping: Record<string, string>; missing_columns: string[]; fields: Record<string, string>
  total_rows: number; valid_rows: number; orders: number; parcels: number; new_parcels: number; existing_parcels: number
  errors: { row: number; code: string; message: string }[]; error_count: number; pending_prescans: number
  reconciled_scans?: number; reconciled_duplicates?: number
  preview: { order_id: string; channel: string; shop: string; lines: number; parcels: { tracking_code: string; exists: boolean; carrier_name: string; due_date: string; status: string }[] }[]
}
export interface ImportTemplate { id: number; name: string; mapping: Record<string, string> }
export interface OrdersTemplateInfo { full: { headers: string[]; fields: Record<string, string>; required: string[]; statuses: string[] } }

export interface ScanExceptionItem {
  id: number; kind: ScanResult; status: 'open' | 'resolved'; code: string; message: string; at: string | null; by: string; warehouse_name: string | null
  shipment_id: string | null; reason: string; resolved_by: string; resolved_at: string | null
}

// ---------------------------------------------------------------- formatting helpers

const pad = (n: number) => String(n).padStart(2, '0')
export const isoOf = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
/** Local (browser) calendar date; the warehouse works in Vietnam time. */
export const localToday = () => isoOf(new Date())
export const addDays = (iso: string, n: number) => { const d = new Date(`${iso}T00:00:00`); d.setDate(d.getDate() + n); return isoOf(d) }
export const mondayOf = (iso: string) => { const d = new Date(`${iso}T00:00:00`); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return isoOf(d) }

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return `${pad(d.getHours())}:${pad(d.getMinutes())} ${pad(d.getDate())}/${pad(d.getMonth() + 1)}`
}
export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}
/** 53.5 -> "2 ngày 5 giờ"; 5.5 -> "5,5 giờ". */
export function fmtAge(hours: number | null | undefined): string {
  if (hours == null) return '—'
  if (hours >= 48) return `${Math.floor(hours / 24)} ngày ${Math.floor(hours % 24)} giờ`
  return `${hours.toFixed(1).replace('.', ',')} giờ`
}
export const orderLabel = (s: Pick<Shipment, 'order_number' | 'order_ref'>) => s.order_number || s.order_ref

// ---------------------------------------------------------------- CSV

const csvCell = (v: unknown) => {
  const s = v == null ? '' : String(v)
  return /[",\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}
export const toCsv = (rows: unknown[][]) => rows.map((r) => r.map(csvCell).join(',')).join('\r\n')

export function downloadText(filename: string, text: string, mime = 'text/csv') {
  const blob = new Blob(['﻿' + text], { type: `${mime};charset=utf-8` })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export const SHIPMENT_CSV_HEAD = ['Mã vận đơn', 'Đơn vị vận chuyển', 'Mã đơn hàng', 'Kênh', 'Gian hàng', 'Kho', 'Trạng thái', 'Nguồn', 'Ngày cần xuất', 'Quét lúc', 'Người quét', 'Ca', 'Phiếu bàn giao', 'Bàn giao lúc', 'Ghi chú']
export const SOURCE_NAME: Record<string, string> = { manual: 'Tạo tay', import: 'Danh sách rút gọn', pdf: 'Tem PDF', file: 'File đơn hàng đầy đủ' }
export const shipmentCsvRow = (s: Shipment) => [
  s.tracking_code, s.carrier_name, orderLabel(s), CHANNEL_LABEL[s.order_channel] ?? s.order_channel, s.shop, s.warehouse_name ?? '', STATE_NAME[s.state],
  SOURCE_NAME[s.source] ?? s.source, s.ship_date ?? '', s.scanned_at ?? '', s.scanned_by_name, s.shift_name ?? '', s.handover_number ?? '', s.handed_over_at ?? '', s.note,
]

/** Fetches every page of /wms/shipments for the given filters (cap 20.000 rows) and returns CSV text. */
export async function exportShipmentsCsv(query: Record<string, string | number | boolean | undefined>, cap = 20000): Promise<{ csv: string; count: number; truncated: boolean }> {
  const rows: Shipment[] = []
  let total = 0
  while (rows.length < cap) {
    const page = await get<ShipmentsPage>('/wms/shipments', { ...query, limit: 500, offset: rows.length })
    total = page.total
    rows.push(...page.items)
    if (!page.items.length || rows.length >= total) break
  }
  return { csv: toCsv([SHIPMENT_CSV_HEAD, ...rows.map(shipmentCsvRow)]), count: rows.length, truncated: rows.length < total }
}

export const IMPORT_TEMPLATE_CSV = toCsv([
  ['Mã vận đơn', 'Mã đơn hàng', 'Đơn vị vận chuyển', 'Ngày'],
  ['SPXVN012345678', '2600000001', 'SPX Express', '2026-11-20'],
  ['GHN8800112233', 'SI-20261120-001', 'GHN', '2026-11-20'],
])

export function lsGet(key: string): string {
  try { return localStorage.getItem(key) ?? '' } catch { return '' }
}
export function lsSet(key: string, v: string) {
  try { localStorage.setItem(key, v) } catch { /* private mode */ }
}
