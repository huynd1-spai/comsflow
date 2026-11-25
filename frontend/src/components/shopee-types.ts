export interface ShopeeDay { date: string; gmv: number; orders: number; fees: number; ads: number; cogs: number; profit: number; agency: number; returnReserve: number }

export interface ShopeeOrder {
  date: string; order: string; status: string; code: string; qty: number; returnQty: number
  gmv: number; gross: number; returnedRevenue: number; returnReserve: number; fees: number; returnShipping: number
  agency: number; cogs: number; ads: number; profit: number; missingCost: number; returnFlagUnquantified: boolean
}

export interface ShopeeCode { code: string; gmv: number; ads: number; fees: number; cogs: number; agency: number; profit: number; orders: number }

export interface ShopeeReport {
  channel: 'shopee'
  from: string; to: string
  daily: ShopeeDay[]
  orders: ShopeeOrder[]
  orders_truncated?: number
  codes: ShopeeCode[]
  total: {
    gmv: number; gross: number; returnedRevenue: number; returnReserve: number; fees: number; returnShipping: number; agency: number
    cogs: number; adsActual: number; profitAfter: number; adsBeforeTax: number; adsVat: number; orders: number; canceledOrders: number
    returnedOrders: number; skuLines: number; missingCostLines: number; settle: number
  }
  profit: number
  warnings: string[]
  quality: {
    adsComplete: boolean; adsOverlapping: boolean
    adsPeriods: { from: string; to: string; rows: number; spend: number }[]
    missingCostLines: number
    missingCostDetails: { order: string; date: string; title: string; variation: string; sellerSku: string; code: string; qty: number; reason: string; comboSuspected: boolean }[]
    comboReviewDetails: { order: string; date: string; title: string; variation: string; code: string; qty: number; mult: number }[]
    suspiciousBundle: number; rows: number; validOrders: number; canceledOrders: number; returnOrders: number
    missingDates: string[]
    ready: boolean
  }
}

export interface ShopeeSettings { returnRate: number; agencyRate: number; agencyBase: string; returnCostRecovery: number; adsVatRate: number }
