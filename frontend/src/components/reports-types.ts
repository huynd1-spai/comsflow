import type { ChannelSummary, ExpenseAllocation } from '../lib/types'

export type SnapshotStatus = 'saved' | 'provisional' | 'closed' | 'verified'

export interface SnapshotRow {
  id: string
  channel: string
  period_start: string
  period_end: string
  revision: number
  status: SnapshotStatus
  title: string
  created_at: string
  closed_at: string | null
  summary?: { gmv: number | null; profit: number | null; additional_expense: number | null; profit_base: number | null }
}

export interface SnapshotDetail extends SnapshotRow {
  data: {
    channels: ChannelSummary[]
    total: Record<string, number>
    expense_allocation: ExpenseAllocation
    reports: Record<string, { daily?: Record<string, number | string>[]; warnings?: string[] }>
    settings: Record<string, Record<string, number | string>>
    calculation?: string
    taken_at?: string
  }
}

export const STATUS_LABEL: Record<SnapshotStatus, string> = { saved: 'Đã lưu', provisional: 'Tạm tính', closed: 'Đã khóa', verified: 'Đã đối soát' }
export const STATUS_TONE: Record<SnapshotStatus, 'green' | 'amber' | 'blue' | 'gray'> = { saved: 'gray', provisional: 'amber', closed: 'blue', verified: 'green' }
