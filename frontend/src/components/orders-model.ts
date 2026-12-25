// Orders module (Đơn hàng & bán hàng đa kênh): shared types, labels and CSV helper.
// Shapes mirror backend/app/services/orders.py and backend/app/routers/orders.py.
import type { DiscountType, RetailAmounts, RetailLineDto, RetailOrder } from './retail-model'

export type OrderChannel = 'tiktok' | 'shopee' | 'retail' | 'wholesale' | 'internal'
export const ORDER_CHANNELS: OrderChannel[] = ['tiktok', 'shopee', 'retail', 'wholesale', 'internal']
export const CHANNEL_NAME: Record<OrderChannel, string> = {
  tiktok: 'TikTok Shop', shopee: 'Shopee', retail: 'Bán lẻ', wholesale: 'Đơn sỉ', internal: 'Đơn nội bộ',
}

export type UnifiedStatus = 'draft' | 'confirmed' | 'processing' | 'completed' | 'cancelled' | 'returned'
export const STATUS_NAME: Record<string, string> = {
  draft: 'Nháp', confirmed: 'Đã xác nhận', processing: 'Đang xử lý', completed: 'Hoàn thành', cancelled: 'Đã hủy', returned: 'Hoàn/trả',
}
export const STATUS_ORDER: UnifiedStatus[] = ['draft', 'confirmed', 'processing', 'completed', 'cancelled', 'returned']
export type StatusTone = 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand'
export const statusTone = (s: string): StatusTone => {
  switch (s) {
    case 'completed': return 'green'
    case 'confirmed': return 'blue'
    case 'processing': return 'brand'
    case 'draft': return 'amber'
    case 'returned': return 'red'
    default: return 'gray'
  }
}

// ---------------------------------------------------------------- GET /orders/summary

export interface OrdersChannelSummary {
  channel: OrderChannel
  orders: number
  qty: number
  revenue: number
  by_status: Record<string, number>
  first_date: string | null
  last_date: string | null
  synced_by: 'import' | 'native'
  last_import_at: string | null
}

export interface UnmappedCode { code: string; orders: number; channels: OrderChannel[] }

export interface OrdersSummary {
  from: string
  to: string
  channels: OrdersChannelSummary[]
  daily: { date: string; channel: OrderChannel; done: number; pending: number; closed: number; revenue: number }[]
  total_orders: number
  total_revenue: number
  unmapped_codes: UnmappedCode[]
  notes: string[]
}

// ---------------------------------------------------------------- GET /orders

export interface UnifiedOrder {
  channel: OrderChannel
  ref: string
  number: string
  date: string
  customer: string
  qty: number
  revenue: number
  settle: number | null
  status: UnifiedStatus
  status_label: string
  status_text: string
  codes: string[]
  source: 'imported' | 'native'
}

export interface OrdersPage { total: number; total_revenue: number; items: UnifiedOrder[] }

// ---------------------------------------------------------------- wholesale / internal orders

export type SalesType = 'wholesale' | 'internal'
export type SalesStatus = 'draft' | 'confirmed' | 'completed' | 'cancelled'

// Keep in sync with backend/app/engines/sales_orders.py TRANSITIONS / EDITABLE.
export const SALES_TRANSITIONS: Record<SalesStatus, SalesStatus[]> = {
  draft: ['confirmed', 'cancelled'],
  confirmed: ['completed', 'draft', 'cancelled'],
  completed: ['cancelled'],
  cancelled: [],
}
export const SALES_EDITABLE: SalesStatus[] = ['draft', 'confirmed']

export interface SalesOrder {
  id: string
  number: string
  order_type: SalesType
  date: string
  status: SalesStatus
  partner_id: string | null
  partner_name?: string | null
  warehouse_id: number | null
  customer_name: string
  phone: string
  address: string
  purpose: string
  note: string
  discount_type: DiscountType | null
  discount_value: number
  shipping_charged: number
  shipping_cost: number
  other_cost: number
  paid_amount: number
  version: number
  created_at: string | null
  updated_at: string | null
  lines: RetailLineDto[]
  amounts: RetailAmounts
}

export interface PartnerLite { id: string; type: string; code: string; name: string; phone: string; address: string; status: string }
export interface WarehouseLite { id: number; code: string; name: string; status: string }
export interface ProductLite { id: string; code: string; name: string; status: string }

export const PARTNER_TYPE_NAME: Record<string, string> = { customer: 'Khách hàng', koc: 'KOC', agency: 'Agency', supplier: 'Nhà cung cấp', carrier: 'Vận chuyển' }
export const PURPOSE_SUGGESTIONS = ['Gửi mẫu', 'Gửi KOC', 'Quà tặng', 'Dùng nội bộ']

// ---------------------------------------------------------------- GET /orders/detail/{channel}/{ref}

export type OrderDetail =
  | { channel: 'tiktok' | 'shopee'; ref: string; source: 'imported'; date: string | null; rows: Record<string, unknown>[]; import_upload_id: string | null }
  // finance_hidden: the server blanked cost, profit and customer contact because this role has no finance access
  | { channel: 'retail'; ref: string; source: 'native'; order: RetailOrder & { finance_hidden?: boolean } }
  | { channel: 'wholesale' | 'internal'; ref: string; source: 'native'; order: SalesOrder }

// ---------------------------------------------------------------- CSV (client side)

/** Neutralise spreadsheet formulas in free text. */
export function csvCell(v: string | number | null | undefined): string {
  let s = v == null ? '' : String(v)
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

export function ordersListToCsv(items: UnifiedOrder[]): string {
  const head = ['Ngày', 'Số đơn', 'Kênh', 'Khách hàng', 'Số lượng', 'Doanh thu', 'Trạng thái', 'Trạng thái gốc', 'Nguồn', 'Mã sản phẩm']
  const rows = items.map((o) => [
    o.date, csvCell(o.number), CHANNEL_NAME[o.channel] ?? o.channel, csvCell(o.customer), String(o.qty), String(Math.round(o.revenue)),
    o.status_label, csvCell(o.status_text), o.source === 'imported' ? 'File nhập' : 'Nhập trong ERP', csvCell(o.codes.join(' ')),
  ].join(','))
  return '﻿' + [head.join(','), ...rows].join('\r\n')
}
