// Retail (Bán lẻ) shared types and the client-side mirror of BR-04.
// The server's `amounts` object is always the source of truth after a save; this file only powers the live preview.

export type DiscountType = 'amount' | 'percent'
export type OrderStatus = 'draft' | 'completed' | 'cancelled'
export type CostMode = 'auto' | 'manual'

export interface RetailLineDto {
  id?: number
  product_code: string
  product_name: string
  variation: string
  quantity: number
  unit_price: number
  discount_type: DiscountType | null
  discount_value: number
  cost_mode: CostMode
  unit_cost: number | null
  cost_key: string
  cost_origin: string
  cost_note: string
  shirts_per_unit: number
  pants_per_unit: number
  other_per_unit: number
}

export interface RetailLineAmounts {
  gross: number
  discount: number
  net: number
  cogs: number | null
  shirts: number
  pants: number
  other: number
}

export interface RetailAmounts {
  gross: number
  line_discount: number
  order_discount: number
  goods_revenue: number
  shipping_charged: number
  revenue: number
  cogs: number
  missing_cost: boolean
  direct_other: number
  profit_before_allocation: number
  remaining: number
  shirts: number
  pants: number
  other_items: number
  lines: RetailLineAmounts[]
}

export interface RetailOrder {
  id: string
  number: string
  date: string
  status: OrderStatus
  customer_name: string
  phone: string
  address: string
  source: string
  payment_method: string
  note: string
  discount_type: DiscountType | null
  discount_value: number
  shipping_charged: number
  shipping_cost: number
  other_cost: number
  paid_amount: number
  version: number
  lines: RetailLineDto[]
  amounts: RetailAmounts
}

export interface RetailSummary {
  from: string
  to: string
  kpi: { orders: number; revenue: number; cogs: number; direct_other: number; profit_before_allocation: number; shirts: number }
  daily: { date: string; orders: number; revenue: number; cogs: number; direct_other: number; profit_before_allocation: number; shirts: number }[]
  products: { product_code: string; quantity: number; revenue: number; cogs: number }[]
  counts: { draft: number; completed: number; cancelled: number }
  warnings: string[]
}

export interface ResolveCostResult {
  status: 'ok' | 'review' | 'missing'
  reason: string
  unit_cost: number | null
  cost_key?: string
  cost_origin?: string
  shirts_per_unit?: number
  pants_per_unit?: number
  other_per_unit?: number
}

export const STATUS_LABEL: Record<OrderStatus, string> = { draft: 'Nháp', completed: 'Hoàn thành', cancelled: 'Đã hủy' }
export const STATUS_TONE: Record<OrderStatus, 'amber' | 'green' | 'gray'> = { draft: 'amber', completed: 'green', cancelled: 'gray' }

// ---------------------------------------------------------------- input helpers

const pad = (n: number) => String(n).padStart(2, '0')
/** Today in the user's local time zone (UTC based helpers would give yesterday early in the morning in Vietnam). */
export const localToday = (): string => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` }

export const onlyDigits = (s: string): string => s.replace(/\D/g, '')
export const onlyDecimal = (s: string): string => {
  const t = s.replace(',', '.').replace(/[^0-9.]/g, '')
  const i = t.indexOf('.')
  return i < 0 ? t : t.slice(0, i + 1) + t.slice(i + 1).replace(/\./g, '')
}
export const toNum = (s: string): number => { const n = Number(s); return s.trim() === '' || Number.isNaN(n) ? 0 : n }

// ---------------------------------------------------------------- BR-04

export function discountOf(base: number, type: DiscountType | '' | null, value: number): number {
  if (!type || !value) return 0
  if (type === 'percent') {
    const v = Math.min(Math.max(value, 0), 100)
    return Math.min(base, Math.round((base * v) / 100))
  }
  return Math.min(base, Math.max(0, Math.round(value)))
}

export interface PreviewLineInput { quantity: number; unit_price: number; discount_type: DiscountType | ''; discount_value: number; unit_cost: number | null; shirts_per_unit: number; pants_per_unit: number; other_per_unit: number }
export interface PreviewInput {
  lines: PreviewLineInput[]
  discount_type: DiscountType | ''
  discount_value: number
  shipping_charged: number
  shipping_cost: number
  other_cost: number
  paid_amount: number
}
export interface Preview {
  gross: number
  lineDiscount: number
  netAfterLines: number
  orderDiscount: number
  goods: number
  shippingCharged: number
  revenue: number
  cogs: number
  missingCost: boolean
  directOther: number
  profit: number
  remaining: number
  shirts: number
  pants: number
  other: number
  lines: { gross: number; discount: number; net: number; cogs: number | null }[]
}

export function previewTotals(f: PreviewInput): Preview {
  const lines = f.lines.map((l) => {
    const gross = l.quantity * l.unit_price
    const discount = discountOf(gross, l.discount_type, l.discount_value)
    return { gross, discount, net: gross - discount, cogs: l.unit_cost == null ? null : l.quantity * l.unit_cost }
  })
  const gross = lines.reduce((a, l) => a + l.gross, 0)
  const lineDiscount = lines.reduce((a, l) => a + l.discount, 0)
  const netAfterLines = gross - lineDiscount
  const orderDiscount = discountOf(netAfterLines, f.discount_type, f.discount_value)
  const goods = netAfterLines - orderDiscount
  const revenue = goods + f.shipping_charged
  const cogs = lines.reduce((a, l) => a + (l.cogs ?? 0), 0)
  const directOther = f.shipping_cost + f.other_cost
  return {
    gross, lineDiscount, netAfterLines, orderDiscount, goods, shippingCharged: f.shipping_charged, revenue, cogs,
    missingCost: lines.some((l) => l.cogs == null), directOther, profit: revenue - cogs - directOther,
    remaining: Math.max(0, revenue - f.paid_amount),
    shirts: f.lines.reduce((a, l) => a + l.quantity * l.shirts_per_unit, 0),
    pants: f.lines.reduce((a, l) => a + l.quantity * l.pants_per_unit, 0),
    other: f.lines.reduce((a, l) => a + l.quantity * l.other_per_unit, 0),
    lines,
  }
}

// ---------------------------------------------------------------- CSV (client side)

/** Neutralise spreadsheet formulas in free text; keep a phone number as text so the leading zero survives. */
function csvText(v: string, asPhone = false): string {
  let s = v
  if (asPhone && /^\+?\d+$/.test(s)) return `"=""${s}"""`
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

export function ordersToCsv(orders: RetailOrder[]): string {
  const head = ['Số đơn', 'Ngày', 'Khách hàng', 'Điện thoại', 'Trạng thái', 'Doanh thu', 'Giá vốn', 'LN trước phân bổ', 'Còn phải trả']
  const rows = orders.map((o) => [
    csvText(o.number), o.date, csvText(o.customer_name), csvText(o.phone, true), STATUS_LABEL[o.status],
    String(o.amounts.revenue), String(o.amounts.cogs), String(o.amounts.profit_before_allocation), String(o.amounts.remaining),
  ].join(','))
  return '﻿' + [head.join(','), ...rows].join('\r\n')
}

export function downloadText(filename: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
