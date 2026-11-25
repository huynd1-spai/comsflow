import { ApiError } from '../lib/api'

export type CaseStatus = 'expected' | 'received' | 'inspecting' | 'inspected' | 'resolved' | 'closed' | 'cancelled'
export type Disposition = 'pending' | 'restock' | 'repair' | 'scrap' | 'supplier' | 'claim'
export type ClaimStatus = 'none' | 'filed' | 'approved' | 'rejected' | 'paid'

export interface ReturnItem {
  id: number; product_code: string; variation: string
  qty_expected: number; qty_received: number; qty_good: number; qty_damaged: number; qty_missing: number
  condition_id: number | null; condition_label: string | null; restockable: boolean
  disposition: Disposition; restocked_qty: number; restock_remaining: number; physical: number; variance: number; note: string
}
export interface CaseEvent { id: number; at: string; user_id: string | null; action: string; message: string; data: Record<string, unknown> }
export interface ReturnCase {
  id: string; number: string; tracking_code: string; order_channel: string; order_number: string; carrier: string; warehouse_id: number | null
  source: string; status: CaseStatus; status_label: string; unmatched: boolean
  reason_id: number | null; reason_label: string | null; reason_side: string | null; reason_text: string; return_date: string
  received_at: string | null; inspected_at: string | null; resolved_at: string | null; closed_at: string | null
  claim_amount: number; claim_status: ClaimStatus; claim_status_label: string; claim_paid_amount: number; claim_evidence: string; claim_note: string
  note: string; version: number; created_at: string; age_days: number; items: ReturnItem[]
  totals: { expected: number; received: number; good: number; damaged: number; missing: number; restocked: number; variance: number }
  events?: CaseEvent[]
}
export interface CasesPage { total: number; items: ReturnCase[]; counts: Record<CaseStatus, number> }
export interface Condition { id: number; code: string; label: string; restockable: boolean; default_disposition: Disposition; active: boolean; sort_order: number; version: number }
export interface Reason { id: number; code: string; label: string; side: 'customer' | 'seller' | 'carrier'; active: boolean; sort_order: number; version: number }
export interface ReturnsConfig { conditions: Condition[]; reasons: Reason[]; dispositions: { value: Disposition; label: string }[]; sides: string[] }
export interface Summary { counts: Record<CaseStatus, number>; open: number; uninspected: number; awaiting_decision: number; open_claims_value: number }

export const STATUS_NAME: Record<CaseStatus, string> = {
  expected: 'Dự kiến hoàn', received: 'Đã nhận, chưa kiểm', inspecting: 'Đang kiểm', inspected: 'Đã kiểm', resolved: 'Đã xử lý', closed: 'Đã đóng', cancelled: 'Đã hủy',
}
export const STATUS_TONE: Record<CaseStatus, 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand'> = {
  expected: 'gray', received: 'amber', inspecting: 'blue', inspected: 'brand', resolved: 'green', closed: 'gray', cancelled: 'red',
}
export const DISP_NAME: Record<Disposition, string> = {
  pending: 'Chưa quyết định', restock: 'Nhập lại kho', repair: 'Sửa chữa', scrap: 'Tiêu hủy', supplier: 'Trả nhà cung cấp', claim: 'Khiếu nại ĐVVC',
}
export const CLAIM_NAME: Record<ClaimStatus, string> = {
  none: 'Chưa khiếu nại', filed: 'Đã gửi khiếu nại', approved: 'Được chấp nhận', rejected: 'Bị từ chối', paid: 'Đã được bồi thường',
}
export const SIDE_NAME: Record<string, string> = { customer: 'Khách hàng', seller: 'Shop / sản xuất', carrier: 'Đơn vị vận chuyển' }
export const SOURCE_NAME: Record<string, string> = { manual: 'Nhập tay', import: 'File đã nhập', expected: 'Dự kiến', orders: 'Từ đơn hàng', scan: 'Quét kho' }
export const CHANNEL_OPTIONS = [['tiktok', 'TikTok Shop'], ['shopee', 'Shopee'], ['retail', 'Bán lẻ'], ['lazada', 'Lazada'], ['other', 'Khác']] as const
export const channelLabel = (c: string): string => CHANNEL_OPTIONS.find(([k]) => k === c)?.[1] ?? (c === 'khac' || !c ? 'Chưa rõ' : c)

/** Server message plus the list of detailed errors (422) as one readable string. */
export function errText(e: unknown): string {
  if (e instanceof ApiError) return e.errors.length ? `${e.message} ${e.errors.join(' ')}` : e.message
  return e instanceof Error ? e.message : 'Có lỗi xảy ra.'
}

export const ageText = (days: number): string => (days <= 0 ? 'hôm nay' : `${days} ngày`)
export const ageTone = (days: number): 'green' | 'amber' | 'red' => (days >= 7 ? 'red' : days >= 3 ? 'amber' : 'green')
export const fmtDateTime = (iso: string | null | undefined): string => {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' })
}

/** Short WebAudio beep for scan feedback; silently does nothing when audio is not available. */
export function beep(kind: 'ok' | 'warn' | 'err'): void {
  try {
    const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AC) return
    const ctx = new AC()
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.frequency.value = kind === 'ok' ? 880 : kind === 'warn' ? 520 : 220
    osc.type = kind === 'err' ? 'sawtooth' : 'sine'
    gain.gain.value = 0.08
    osc.connect(gain)
    gain.connect(ctx.destination)
    osc.start()
    osc.stop(ctx.currentTime + (kind === 'ok' ? 0.12 : 0.28))
    osc.onended = () => { void ctx.close() }
  } catch { /* audio is a nicety */ }
}
