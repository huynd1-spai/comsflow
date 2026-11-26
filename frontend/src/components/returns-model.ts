import { ApiError, session } from '../lib/api'

export type Disposition = 'pending' | 'restock' | 'repair' | 'scrap' | 'supplier' | 'claim'
export type PrimaryState = 'received' | 'needs_check' | 'in_transit' | 'suspected_lost' | 'lost' | 'not_required' | 'awaiting_customer' | 'verify' | 'closed'

export interface ReturnItem {
  id: number; item_key: string; sku_id: string; seller_sku: string; product_code: string; name: string; variation: string; color: string; size: string
  unit_amount: number | null; qty_expected: number; qty_received: number | null; qty_good: number; qty_damaged: number; qty_missing: number
  condition_code: string; condition_label: string | null; restockable: boolean; disposition: Disposition; restocked_qty: number; restock_remaining: number
  active: boolean; note: string
}
export interface Parcel {
  id: string; tracking_code: string; carrier_id: string | null; carrier_name: string; source_carrier: string; carrier_origin: string; carrier_conflict: boolean
  active: boolean; received_at: string | null; received_by_name: string
}
export interface Claim {
  id: string; parcel_id: string | null; claim_type: string; responsible_party: string; carrier_name: string; assigned_to: string | null; assigned_name: string
  status: string; status_label: string; reason: string; deadline: string | null; requested: number | null; approved: number | null; received: number | null
  received_on: string | null; opened_at: string | null; closed_at: string | null; version: number
}
export interface CaseEvent { id: number; at: string | null; by: string; action: string; code: string; message: string }
export interface Inspection {
  id: number; at: string | null; by: string; condition: string; condition_label: string; parcel_id: string | null; note: string; location: string
  items: { id: number; quantity: number; condition: string | null; qty_good: number | null }[]
}
export interface Media { id: string; filename: string; mime: string; size: number; created_at?: string | null }
export interface CaseBrief {
  id: string; number: string; order_channel: string; shop: string; external_id: string; workflow: string; workflow_label: string; order_number: string
  warehouse_id: number | null; source: string; carrier: string; tracking_codes: string[]; platform_status: string; platform_substatus: string; return_type: string
  reason_id: number | null; reason_label: string | null; reason_side: string | null; reason_text: string; reason_group: string; reason_group_label: string | null
  return_date: string; ordered_at: string | null; cancelled_at: string | null; obligation: string; obligation_label: string | null; obligation_verified: boolean
  shipping_state: string; shipping_label: string | null; order_amount: number | null; refund_amount: number | null; goods_value: number | null
  refund_paid: boolean; refund_only: boolean; financial_conflict: boolean; primary_state: PrimaryState; state_label: string; has_receipt: boolean
  data_conflict: boolean; quantity_known: boolean; received_full: boolean; goods_problem: boolean; expected_qty: number; received_qty: number
  parcel_count: number; received_parcels: number; received_at: string | null; inspection_status: string; inspection_label: string; inspection_partial: boolean
  inspection_stale: boolean; inspected_at: string | null; processing_status: string; processing_label: string; assigned_to: string | null; assigned_name: string
  expected_at: string | null; overdue: boolean; no_physical_return: boolean; verification_status: string; verification_result: string; location: string
  source_inactive: boolean; note: string; version: number; created_at: string
  claims: { open: number; total: number; requested: number; approved: number; received: number }
  items: ReturnItem[]
}
export interface ReturnCase extends CaseBrief {
  parcels: Parcel[]; claim_list: Claim[]; events: CaseEvent[]; inspections: Inspection[]; media: Media[]
  receipts: { id: string; received_at: string | null; by: string; tracking_code: string; source: string; courier_name: string; active: boolean; match_state: string; sku_evidence: { sku: string; quantity: number }[] }[]
}
export interface CasesPage { total: number; items: CaseBrief[]; counts: Record<string, number> }

export interface Option { value: string; label: string }
export interface Condition { id: number; code: string; label: string; restockable: boolean; default_disposition: Disposition; version: number }
export interface Reason { id: number; code: string; label: string; side: 'customer' | 'seller' | 'carrier'; active: boolean; sort_order: number; version: number }
export interface ReturnsConfig {
  conditions: Condition[]; reasons: Reason[]; dispositions: Option[]; processing: Option[]; verification: Option[]; claim_statuses: Option[]; parties: Option[]
  states: Option[]; reason_groups: Option[]; kinds: Option[]; channels: string[]; sides: string[]
}
export interface Summary { counts: Record<string, number>; open: number; waiting_inspection: number; waiting_receipts: number; needs_check: number }
export interface Receipt {
  id: string; warehouse_id: number; tracking_code: string; order_code: string; shop: string; carrier_name: string; received_at: string | null; by: string
  employee_source: string; courier_name: string; note: string; source: string; shift_name: string; match_state: string; active: boolean; case_id: string | null
  case_number: string | null; sku_evidence: { sku: string; quantity: number }[]; version: number
}
export interface HandoverSession {
  id: string; warehouse_id: number; carrier_id: string | null; carrier_name: string; courier_name: string; note: string; created_by: string | null
  created_by_name: string; started_at: string | null; closed_at: string | null; parcels: number; receipts?: Receipt[]; media?: Media[]
}
export interface Warehouse { id: number; code: string; name: string }
export interface CarrierOption { id: string; name: string }
export interface MemberOption { id: string; name: string; role: string }

export const SIDE_NAME: Record<string, string> = { customer: 'Khách hàng', seller: 'Shop / sản xuất', carrier: 'Đơn vị vận chuyển' }
export const SOURCE_NAME: Record<string, string> = { manual: 'Nhập tay', import: 'File nguồn', orders: 'Từ module Đơn hàng', scan: 'Quét kho', warehouse_file: 'File kho đã nhận' }
export const MATCH_NAME: Record<string, string> = { unmatched: 'Chưa có nguồn', matched: 'Đã ghép', ambiguous: 'Cần xác minh', conflict: 'Xung đột' }
export const CHANNEL_NAME: Record<string, string> = { tiktok: 'TikTok Shop', shopee: 'Shopee', retail: 'Bán lẻ', lazada: 'Lazada', wholesale: 'Đơn sỉ', internal: 'Đơn nội bộ', other: 'Khác' }
export const channelLabel = (c: string): string => CHANNEL_NAME[c] ?? (c === 'khac' || !c ? 'Chưa rõ' : c)
export const STATE_TONE: Record<PrimaryState, 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand'> = {
  received: 'green', needs_check: 'red', in_transit: 'blue', suspected_lost: 'red', lost: 'red', not_required: 'gray', awaiting_customer: 'gray', verify: 'amber', closed: 'gray',
}
export const labelOf = (options: Option[] | undefined, value: string) => options?.find((o) => o.value === value)?.label ?? value

/** Server message plus the list of detailed errors (422) as one readable string. */
export function errText(e: unknown): string {
  if (e instanceof ApiError) return e.errors.length ? `${e.message} ${e.errors.join(' ')}` : e.message
  return e instanceof Error ? e.message : 'Có lỗi xảy ra.'
}

export const fmtDateTime = (iso: string | null | undefined): string => {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' })
}

/** Protected files need the session headers, so they are fetched and then handed to the browser as a download. */
export async function downloadFile(path: string, filename: string, query: Record<string, string | undefined> = {}): Promise<void> {
  const url = new URL(`/api${path}`, window.location.origin)
  for (const [k, v] of Object.entries(query)) if (v) url.searchParams.set(k, v)
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  const res = await fetch(url, { headers })
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail : (detail as { message?: string } | undefined)?.message
    throw new ApiError(res.status, message ?? `Không tải được tệp (lỗi ${res.status}).`, detail)
  }
  const blob = await res.blob()
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(href), 10_000)
}
