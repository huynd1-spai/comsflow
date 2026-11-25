export interface TiktokDay {
  date: string
  source: 'auto' | 'manual'
  sourceNote?: string
  gmv: number; gmvAfter: number; settle: number; settleAfter: number
  adsRaw: number; adsTax: number; adsActual: number
  taxFeeBase: number; taxExtra: number; taxDeduction: number
  cogs: number; cogsAfter: number; shirts: number; orderCount?: number
  ops: number; refundLoss: number
  profitPre: number; profitAfter: number; profitAfterReserve: number
}

export interface TiktokTotal {
  gmv: number; gmvAfter: number; settle: number; settleAfter: number
  adsRaw: number; adsTax: number; adsActual: number
  taxFeeBase: number; taxExtra: number; taxDeduction: number
  cogs: number; cogsAfter: number; shirts: number; orders: number
  ops: number; refundLoss: number
  profitPre: number; profitAfter: number; profitAfterReserve: number
}

export interface TiktokAuditRow {
  family: string | null; costKey: string | null; unitCost: number | null
  rows: number; lineQty: number; shirts: number; cogs: number; gmv: number; settle: number; unmatched: boolean
}

export interface TiktokAds {
  source: string
  pool: number | null
  covered_days: string[]
  periods: { kind: string; from: string; to: string; spend: number; prorated: boolean }[]
}

export interface TiktokReport {
  channel: 'tiktok'
  from: string; to: string
  daily: TiktokDay[]
  total: TiktokTotal
  assumptions: Record<string, number | string>
  warnings: string[]
  manualDays: string[]
  audit: TiktokAuditRow[]
  ads: TiktokAds
  missing_days: string[]
  quality: { ready: boolean; missing_days: number; ads_missing: boolean; cost_warnings: number }
  diagnostics?: Record<string, number>
}

export interface ManualDay {
  date: string
  enabled: boolean
  source_note: string
  gmv: number; settle: number; cogs: number; ads: number
  shirts: number; orders: number; fee_base: number; ads_in_file_total: number
  assumptions: Record<string, unknown>
  version: number
}

export interface TiktokSettings {
  returnRate: number; opsRate: number; adsVat: number; adsTotal: number
  allocation: string; taxPolicyScope: string; feeVatMode: string; taxTreatment: string; adsSource: string
}

export const ADS_SOURCE_LABEL: Record<string, string> = {
  imported: 'File ADS đã nhập (VIDEO + LIVE)', video: 'Chỉ ADS VIDEO', live: 'Chỉ ADS LIVE', manual: 'Nhập tay tổng ADS',
}
