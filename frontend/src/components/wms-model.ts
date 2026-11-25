import { get } from '../lib/api'

export type ShipmentStatus = 'created' | 'scanned' | 'handed_over' | 'cancelled'
export type ScanResult = 'ok' | 'ok_new' | 'duplicate' | 'rejected' | 'not_found'

export const STATUS_NAME: Record<ShipmentStatus, string> = {
  created: 'Đã tạo', scanned: 'Đã quét xuất kho', handed_over: 'Đã bàn giao', cancelled: 'Đã hủy',
}
export const STATUS_ORDER: ShipmentStatus[] = ['created', 'scanned', 'handed_over', 'cancelled']
export const STATUS_TONE: Record<ShipmentStatus, 'gray' | 'amber' | 'green' | 'red'> = {
  created: 'gray', scanned: 'amber', handed_over: 'green', cancelled: 'red',
}
export const RESULT_NAME: Record<ScanResult, string> = {
  ok: 'Đã quét', ok_new: 'Quét mới', duplicate: 'Quét trùng', rejected: 'Bị từ chối', not_found: 'Không thấy',
}
export const HANDOVER_NAME: Record<string, string> = { open: 'Đang mở', confirmed: 'Đã xác nhận', cancelled: 'Đã hủy' }
export const ORDER_CHANNELS: { id: string; name: string }[] = [
  { id: 'tiktok', name: 'TikTok Shop' }, { id: 'shopee', name: 'Shopee' }, { id: 'retail', name: 'Bán lẻ' },
  { id: 'wholesale', name: 'Đơn sỉ' }, { id: 'internal', name: 'Đơn nội bộ' },
]
export const CHANNEL_LABEL: Record<string, string> = Object.fromEntries(ORDER_CHANNELS.map((c) => [c.id, c.name]))

export interface Shipment {
  id: string
  tracking_code: string
  carrier_id: string | null
  carrier_name: string
  order_channel: string
  order_ref: string
  order_number: string
  warehouse_id: number | null
  warehouse_name: string | null
  status: ShipmentStatus
  status_label: string
  source: 'manual' | 'import' | 'scan'
  unmatched: boolean
  ship_date: string | null
  scanned_at: string | null
  scanned_by_name: string
  staff_id: string | null
  shift_name: string | null
  handover_id: string | null
  handover_number: string | null
  handed_over_at: string | null
  note: string
  version: number
  created_at: string | null
  age_hours?: number | null
}
export interface ScanLogEntry { id: number; result: ScanResult; message: string; at: string | null; by: string; shift: string | null }
export interface ShipmentDetail extends Shipment { scan_logs: ScanLogEntry[] }
export interface ShipmentsPage { total: number; by_status: Partial<Record<ShipmentStatus, number>>; items: Shipment[] }

export interface Warehouse { id: number; code: string; name: string }
export interface Carrier { id: string; code: string; name: string; status: string; tracking_prefixes: string[] }

export interface ResultCounts { ok: number; ok_new: number; duplicate: number; rejected: number; not_found: number; accepted: number; total: number }
export interface Counters { date: string; today: ResultCounts; mine: ResultCounts }
export interface ScanContext extends Counters {
  staff: { id: string; code: string; name: string } | null
  shift: { id: string; name: string; start: string; end: string } | null
  user: { id: string; name: string }
}
export interface ScanResponse {
  result: ScanResult
  message: string
  code: string
  warning: string | null
  first_scan: { scanned_at: string | null; by: string; shift: string | null; status: string; handover_number: string | null } | null
  shipment: Shipment | null
  counters: Counters
}
export interface RecentScan {
  id: number; code: string; result: ScanResult; message: string; at: string | null; by: string
  shipment_id: string | null; carrier_name: string; order_number: string; unmatched: boolean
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
}

export interface ReconcileSummary {
  orders_expected: number; orders_shipped: number; orders_unshipped: number; orders_unshipped_over_48h: number; ship_rate: number
  scanned_in_period: number; handed_over_in_period: number; handover_rate: number; unmatched_scans: number; unmatched_rate: number
  stale_count: number; stale_hours: number; handovers_with_discrepancy: number; discrepancy_parcels: number; discrepancy_net: number
  scan_attempts: number; duplicate_scans: number; duplicate_rate: number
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

export interface Bucket { accepted: number; duplicate: number; rejected: number; total: number }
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

export const SHIPMENT_CSV_HEAD = ['Mã vận đơn', 'Đơn vị vận chuyển', 'Mã đơn hàng', 'Kênh', 'Kho', 'Trạng thái', 'Nguồn', 'Ngày', 'Quét lúc', 'Người quét', 'Ca', 'Phiếu bàn giao', 'Bàn giao lúc', 'Ghi chú']
export const SOURCE_NAME: Record<string, string> = { manual: 'Tạo tay', import: 'Từ file nhập', scan: 'Tạo khi quét' }
export const shipmentCsvRow = (s: Shipment) => [
  s.tracking_code, s.carrier_name, orderLabel(s), CHANNEL_LABEL[s.order_channel] ?? s.order_channel, s.warehouse_name ?? '', STATUS_NAME[s.status],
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

// ---------------------------------------------------------------- sound feedback (WebAudio, silently ignored when unavailable)

let audio: AudioContext | null = null
export function beep(kind: 'ok' | 'warn' | 'error') {
  try {
    const AC = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AC) return
    audio = audio ?? new AC()
    const tones = kind === 'ok' ? [[880, 0.09]] : kind === 'warn' ? [[520, 0.12], [520, 0.12]] : [[220, 0.35]]
    let t = audio.currentTime
    for (const [f, d] of tones) {
      const o = audio.createOscillator()
      const g = audio.createGain()
      o.frequency.value = f
      o.type = kind === 'error' ? 'sawtooth' : 'sine'
      g.gain.value = 0.08
      o.connect(g)
      g.connect(audio.destination)
      o.start(t)
      o.stop(t + d)
      t += d + 0.05
    }
  } catch { /* sound is optional */ }
}

export function lsGet(key: string): string {
  try { return localStorage.getItem(key) ?? '' } catch { return '' }
}
export function lsSet(key: string, v: string) {
  try { localStorage.setItem(key, v) } catch { /* private mode */ }
}
