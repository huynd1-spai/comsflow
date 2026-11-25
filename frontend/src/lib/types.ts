export type Channel = 'tiktok' | 'shopee' | 'retail'

export interface ModuleAccess { read: boolean; write: boolean }
export type ModuleId = 'finance' | 'master' | 'orders' | 'wms' | 'marketing' | 'returns' | 'production' | 'bi'
export interface Permissions { finance: boolean; master_write: boolean; orders_read: boolean; orders_write: boolean; modules: Record<ModuleId, ModuleAccess> }
export interface Workspace { id: string; name: string; role: string; finance_access: boolean; can: Permissions }
export interface Me { id: string; email: string; full_name: string; workspaces: Workspace[] }

export interface ChannelSummary {
  channel: Channel
  revenue_label: string
  gmv: number
  settle: number
  cogs: number
  ads: number
  fees: number
  other_direct: number
  orders: number
  shirts: number
  profit_base: number
  additional_expense: number
  profit: number
  ready: boolean
  warnings: string[]
}

export interface ExpenseAllocation {
  by_channel: Record<Channel, number>
  total: number
  lines: { expense_id: string; name: string; kind: string; channel: Channel; amount: number }[]
  unmatched: { expense_id: string; name: string; channel?: Channel; reason?: string; amount?: number }[]
}

export interface Overview {
  from: string
  to: string
  channels: ChannelSummary[]
  total: Record<string, number>
  expense_allocation: ExpenseAllocation
  all_ready: boolean
  reports: Record<string, { daily: Record<string, number | string>[]; warnings: string[] }>
}

export interface Alert { severity: 'info' | 'warning' | 'danger'; channel: string; code: string; message: string }
