// Additional expenses (Chi phí bổ sung): API shapes and form <-> body conversion. See SRS BR-05..BR-08.

export type ExpenseKind = 'fixed' | 'variable'
export type ExpenseStatus = 'draft' | 'approved'
export type ChannelKey = 'tiktok' | 'shopee' | 'retail'
export type AllocationBasis = 'days' | 'once' | 'gmv' | 'orders' | 'shirts'
export type Driver = 'revenue' | 'order'

export const CHANNEL_KEYS: ChannelKey[] = ['tiktok', 'shopee', 'retail']
export const CHANNEL_NAME: Record<string, string> = { tiktok: 'TikTok', shopee: 'Shopee', retail: 'Bán lẻ', all: 'Tất cả (kiểu cũ)' }
export const BASIS_LABEL: Record<AllocationBasis, string> = {
  days: 'Chia đều theo ngày', once: 'Ghi nhận một lần (ngày bắt đầu)', gmv: 'Theo GMV / doanh thu từng ngày', orders: 'Theo số đơn từng ngày', shirts: 'Theo số áo từng ngày',
}

export interface Expense {
  id: string
  kind: ExpenseKind
  name: string
  category: string
  budget_purpose: string
  channel: 'all' | ChannelKey
  channels: ChannelKey[] | null
  allocation_shares: Record<string, number> | null
  period_start: string | null
  period_end: string | null
  amount: number
  status: ExpenseStatus
  allocation_basis: AllocationBasis
  driver: Driver | null
  rate_percent: number | null
  unit_amount: number | null
  vat_rate: number
  vat_included: boolean
  deduct_vat: boolean
  note: string
  version: number
}

export interface AllocationLine {
  expense_id: string
  name: string
  kind: string
  channel: ChannelKey
  amount: number
  orders?: number
  audit?: { date: string; base: number; rate_percent: number; fee: number; vat_removed: number; amount: number }[]
}
export interface AllocationUnmatched { expense_id: string; name: string; channel?: ChannelKey; reason?: string; amount?: number; partial?: boolean }
export interface AllocationDto {
  by_channel: Record<ChannelKey, number>
  total: number
  lines: AllocationLine[]
  unmatched: AllocationUnmatched[]
}
export interface OverviewAlloc { from: string; to: string; expense_allocation: AllocationDto }

/** BR-06: VAT is removed only when the amount includes VAT AND it is deductible. */
export function netAmount(amount: number, vatRate: number, included: boolean, deduct: boolean): number {
  const v = vatRate / 100
  return deduct && included && v > 0 ? amount / (1 + v) : amount
}

export function sharesText(e: Expense): string {
  if (e.kind === 'variable') {
    const ch = e.channels?.length ? e.channels : e.channel === 'all' ? (['tiktok', 'shopee'] as ChannelKey[]) : [e.channel as ChannelKey]
    return ch.map((c) => CHANNEL_NAME[c]).join(', ') + (e.channels?.length ? '' : ' (kiểu cũ)')
  }
  const sh = e.allocation_shares
  if (sh && Object.keys(sh).length) return CHANNEL_KEYS.filter((c) => (sh[c] ?? 0) > 0).map((c) => `${CHANNEL_NAME[c]} ${sh[c]}%`).join(' · ')
  return e.channel === 'all' ? 'Chia theo thiết lập chung (kiểu cũ)' : `${CHANNEL_NAME[e.channel]} (kiểu cũ)`
}

// ---------------------------------------------------------------- form

export interface ExpenseForm {
  kind: ExpenseKind
  name: string
  category: string
  budget_purpose: string
  note: string
  period_start: string
  period_end: string
  amount: string
  allocation_basis: AllocationBasis
  shareMode: 'shares' | 'legacy'
  shares: Record<ChannelKey, string>
  legacyChannel: 'all' | ChannelKey
  driver: Driver
  rate_percent: string
  unit_amount: string
  channels: Record<ChannelKey, boolean>
  vat_rate: string
  vat_included: boolean
  deduct_vat: boolean
}

export function blankExpense(kind: ExpenseKind, today: string): ExpenseForm {
  return {
    kind, name: '', category: '', budget_purpose: '', note: '', period_start: today, period_end: '', amount: '', allocation_basis: 'days',
    shareMode: 'shares', shares: { tiktok: '', shopee: '', retail: '' }, legacyChannel: 'all', driver: 'revenue', rate_percent: '', unit_amount: '',
    channels: { tiktok: true, shopee: true, retail: false }, vat_rate: '', vat_included: false, deduct_vat: false,
  }
}

const n2s = (n: number | null | undefined) => (n == null || n === 0 ? '' : String(n))

export function fromExpense(e: Expense): ExpenseForm {
  const sh = e.allocation_shares
  const hasShares = !!sh && Object.keys(sh).length > 0
  const varChannels: ChannelKey[] = e.channels?.length ? e.channels : e.channel === 'all' ? ['tiktok', 'shopee'] : [e.channel as ChannelKey]
  return {
    kind: e.kind, name: e.name, category: e.category, budget_purpose: e.budget_purpose, note: e.note, period_start: e.period_start ?? '', period_end: e.period_end ?? '',
    amount: n2s(e.amount), allocation_basis: e.allocation_basis, shareMode: hasShares || e.kind === 'variable' ? 'shares' : 'legacy',
    shares: { tiktok: n2s(sh?.tiktok), shopee: n2s(sh?.shopee), retail: n2s(sh?.retail) }, legacyChannel: e.channel,
    driver: e.driver ?? 'revenue', rate_percent: n2s(e.rate_percent), unit_amount: n2s(e.unit_amount),
    channels: { tiktok: varChannels.includes('tiktok'), shopee: varChannels.includes('shopee'), retail: varChannels.includes('retail') },
    vat_rate: n2s(e.vat_rate), vat_included: e.vat_included, deduct_vat: e.deduct_vat,
  }
}

const num = (s: string) => { const n = Number(s.replace(',', '.')); return s.trim() === '' || Number.isNaN(n) ? 0 : n }

export function shareTotal(f: ExpenseForm): number { return CHANNEL_KEYS.reduce((a, c) => a + num(f.shares[c]), 0) }
export function activeShareChannels(f: ExpenseForm): number { return CHANNEL_KEYS.filter((c) => num(f.shares[c]) > 0).length }

export function validateExpense(f: ExpenseForm): string[] {
  const errs: string[] = []
  if (!f.name.trim()) errs.push('Thiếu tên khoản chi.')
  const vat = num(f.vat_rate)
  if (vat < 0 || vat > 100) errs.push('Thuế VAT phải trong 0..100%.')
  if (f.kind === 'fixed') {
    if (!f.period_start) errs.push('Định phí cần ngày bắt đầu.')
    if (f.allocation_basis !== 'once' && !f.period_end) errs.push('Cần ngày kết thúc kỳ chi phí (chỉ cách "Ghi nhận một lần" mới được bỏ trống).')
    if (f.period_end && f.period_start && f.period_end < f.period_start) errs.push('Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.')
    if (f.amount.trim() === '' || num(f.amount) < 0) errs.push('Số tiền phải là số không âm.')
    if (f.shareMode === 'shares') {
      if (Math.abs(shareTotal(f) - 100) > 0.001) errs.push(`Tỷ lệ phân bổ ba kênh phải tổng bằng 100% (hiện ${shareTotal(f)}%).`)
      if (activeShareChannels(f) > 1 && f.allocation_basis !== 'days' && f.allocation_basis !== 'once') errs.push('Chia cho nhiều kênh chỉ được phân bổ theo ngày hoặc một lần.')
    }
  } else {
    if (!CHANNEL_KEYS.some((c) => f.channels[c])) errs.push('Chọn ít nhất một kênh áp dụng.')
    if (f.driver === 'revenue') {
      const r = num(f.rate_percent)
      if (!(r > 0 && r <= 100)) errs.push('Tỷ lệ % theo doanh thu phải lớn hơn 0 và không quá 100.')
    } else if (f.unit_amount.trim() === '' || num(f.unit_amount) < 0) errs.push('Biến phí theo đơn cần đơn giá không âm.')
  }
  return errs
}

export function toBody(f: ExpenseForm, status: ExpenseStatus, version: number | null) {
  const common = {
    name: f.name.trim(), category: f.category.trim(), budget_purpose: f.budget_purpose.trim(), note: f.note.trim(), status,
    vat_rate: num(f.vat_rate), vat_included: f.vat_included, deduct_vat: f.deduct_vat,
    ...(version != null ? { version } : {}),
  }
  if (f.kind === 'fixed') {
    const legacy = f.shareMode === 'legacy'
    return {
      ...common, kind: 'fixed' as const, channel: legacy ? f.legacyChannel : ('all' as const), channels: null,
      allocation_shares: legacy ? null : { tiktok: num(f.shares.tiktok), shopee: num(f.shares.shopee), retail: num(f.shares.retail) },
      period_start: f.period_start || null, period_end: f.period_end || null, amount: num(f.amount), allocation_basis: f.allocation_basis,
      driver: null, rate_percent: null, unit_amount: null,
    }
  }
  return {
    ...common, kind: 'variable' as const, channel: 'all' as const, channels: CHANNEL_KEYS.filter((c) => f.channels[c]), allocation_shares: null,
    period_start: null, period_end: null, amount: 0, allocation_basis: 'days' as const, driver: f.driver,
    rate_percent: f.driver === 'revenue' ? num(f.rate_percent) : null, unit_amount: f.driver === 'order' ? num(f.unit_amount) : null,
  }
}

/** Body to re-save an existing expense unchanged except for its status (approve / un-approve). */
export function statusBody(e: Expense, status: ExpenseStatus) { return toBody(fromExpense(e), status, e.version) }
