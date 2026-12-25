// Payloads and rules of "Xử lý hậu mãi" (backend/app/routers/returns_v25_aftercare.py), ported from the V25 app's aftercare-domain.
import { ApiError, session } from '../lib/api'
import type { BadgeTone } from './ui'

export const BASE = '/returns/v25/aftercare'
export const STATUSES = ['Mới tiếp nhận', 'Đang xác minh', 'Chờ hoàn tiền', 'Đã hoàn tiền', 'Đã hủy'] as const
export const PAID = 'Đã hoàn tiền'
export const CANCELLED = 'Đã hủy'
export const OPEN = '__open'
export const KIND_LABEL = { category: 'Phân loại', reason: 'Lý do' } as const
export type Kind = keyof typeof KIND_LABEL

export const STATUS_TONE: Record<string, BadgeTone> = { 'Mới tiếp nhận': 'blue', 'Đang xác minh': 'amber', 'Chờ hoàn tiền': 'amber', [PAID]: 'green', [CANCELLED]: 'gray' }

export interface Ticket {
  id: string; ticket_id: string; order_id: string; case_id: string | null; case_number: string | null
  status: string; category_id: string; category_name: string; reason_id: string; reason_name: string
  product_code: string; product_name: string; quantity: number | null; refund_amount: number | null
  customer_name: string | null; customer_phone: string | null; bank_name: string | null; bank_account: string | null; bank_account_masked: string | null
  account_holder: string | null; payment_reference: string; notes: string | null; assigned_to_name: string; created_by_name: string
  updated_by_name: string; created_at: string | null; updated_at: string | null; completed_at: string | null; revision: number; personal_masked: boolean
}
export interface Choice { id: string; name: string; active: boolean }
export interface Kpis { total: number; open: number; paid: number; cancelled: number; open_amount: number; paid_amount: number }
export interface TicketList {
  items: Ticket[]; total: number; page: number; page_size: number; kpis: Kpis; personal_masked: boolean
  filters: { categories: Choice[]; reasons: Choice[]; products: string[]; banks: string[]; assignees: string[]; statuses: string[] }
}
export interface ConfigItem { id: string; kind: Kind; name: string; active: boolean; sort_order: number; revision: number; used: number; updated_by_name: string }
export interface ConfigList { items: ConfigItem[]; kinds: Record<string, string>; can_manage: boolean }
export interface HistoryEvent {
  id: number; event_id: string; action: string; state: string; performed_by_name: string; performed_at: string | null; changed: string[]
  summary: { status: string | null; refund_amount: number | null; category_name: string | null; reason_name: string | null }
}
export interface TicketSaved { ticket: Ticket; already_created: boolean }

export const FIELD_LABEL: Record<string, string> = {
  Refund_Amount: 'Số tiền', Bank_Account: 'Số tài khoản', Bank_Name: 'Ngân hàng', Account_Holder: 'Chủ tài khoản', Status: 'Trạng thái', Customer_Name: 'Khách hàng',
  Order_ID: 'Mã đơn', Product_Code: 'Mã sản phẩm', Product_Name: 'Tên sản phẩm', Reason_ID: 'Lý do', Category_ID: 'Phân loại', Quantity: 'Số lượng',
  Customer_Phone: 'Điện thoại', Assigned_To: 'Người phụ trách', Payment_Reference: 'Mã giao dịch', Notes: 'Ghi chú',
}

export const FILTER_DEFAULTS = { search: '', category: '', reason: '', status: '', product: '', bank: '', assigned: '', from: '', to: '', min: '', max: '' }
export type FilterState = typeof FILTER_DEFAULTS

/** "50.000", "50,000", "50 000", "50.000,00", "50000" -> 50000. Fractions are refused, never rounded (V25 aftercareAmount). */
export function parseAmount(value: string): number {
  const raw = value.trim().replace(/VND|₫|\s/gi, '')
  if (!raw) throw new Error('Nhập số tiền VND.')
  let n: string
  if (/^\d+$/.test(raw)) n = raw
  else if (/^\d{1,3}(?:\.\d{3})+$/.test(raw) || /^\d{1,3}(?:,\d{3})+$/.test(raw)) n = raw.replace(/[.,]/g, '')
  else if (/^(?:\d+|\d{1,3}(?:\.\d{3})+),0{1,2}$/.test(raw)) n = raw.slice(0, raw.lastIndexOf(',')).replace(/\./g, '')
  else if (/^(?:\d+|\d{1,3}(?:,\d{3})+)\.0{1,2}$/.test(raw)) n = raw.slice(0, raw.lastIndexOf('.')).replace(/,/g, '')
  else throw new Error('Nhập số tiền VND nguyên, ví dụ 50.000. Không tự làm tròn số tiền lẻ.')
  const amount = Number(n)
  if (!Number.isSafeInteger(amount) || amount < 0 || amount > 1e12) throw new Error('Số tiền VND không hợp lệ hoặc vượt 1.000 tỷ.')
  return amount
}

/** A new-ticket key that survives a retry; crypto.randomUUID is missing on plain http pages. */
export function newRequestKey(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  const hex = (n: number) => Array.from({ length: n }, () => Math.floor(Math.random() * 16).toString(16)).join('')
  return `${hex(8)}-${hex(4)}-4${hex(3)}-8${hex(3)}-${hex(12)}`
}

export const errorCode = (e: unknown): string => {
  const d = e instanceof ApiError ? (e.detail as { code?: string } | null) : null
  return d && typeof d === 'object' && typeof d.code === 'string' ? d.code : ''
}

/** Query of the list / CSV: empty values are dropped by the api helper. */
export function listQuery(f: FilterState): Record<string, string | number | undefined> {
  const num = (v: string) => { try { return v.trim() ? parseAmount(v) : undefined } catch { return undefined } }
  return { search: f.search.trim() || undefined, category: f.category || undefined, reason: f.reason || undefined, status: f.status || undefined, product: f.product || undefined,
    bank: f.bank || undefined, assigned: f.assigned || undefined, date_from: f.from || undefined, date_to: f.to || undefined, min_amount: num(f.min), max_amount: num(f.max) }
}

/** The amount boxes of the filter: a message when they cannot be read, so the list is not asked with a silently dropped bound. */
export function filterProblem(f: FilterState): string {
  if (f.from && f.to && f.from > f.to) return 'Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.'
  let lo: number | undefined, hi: number | undefined
  try { lo = f.min.trim() ? parseAmount(f.min) : undefined; hi = f.max.trim() ? parseAmount(f.max) : undefined } catch { return 'Khoảng tiền không hợp lệ. Nhập số tiền VND.' }
  return lo !== undefined && hi !== undefined && lo > hi ? 'Số tiền từ phải nhỏ hơn hoặc bằng số tiền đến.' : ''
}

/** Downloads the CSV of the current filter (full bank details: the server only allows owner / admin / manager). */
export async function downloadTicketsCsv(query: Record<string, string | number | undefined>): Promise<void> {
  const url = new URL(`/api${BASE}/export.csv`, window.location.origin)
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== '') url.searchParams.set(k, String(v))
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  let res: Response
  try { res = await fetch(url, { headers }) } catch { throw new Error('Không kết nối được máy chủ. Thử lại sau.') }
  if (!res.ok) {
    let message = `Lỗi ${res.status}`
    try { const j = (await res.json()) as { detail?: unknown }; const d = j.detail; message = typeof d === 'string' ? d : (d as { message?: string })?.message ?? message } catch { /* not json */ }
    throw new Error(message)
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? 'COMSFLOW-Hau-mai.csv'
  const href = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = href; a.download = name; document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}
