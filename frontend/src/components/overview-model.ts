import { todayIso } from '../lib/format'

/** Work states of an order. Keep in sync with STATUS_GROUP in backend/app/services/orders.py. */
export const WORK_GROUPS = {
  done: { label: 'Hoàn thành', statuses: 'completed' },
  pending: { label: 'Đang chờ xử lý', statuses: 'draft,confirmed,processing' },
  closed: { label: 'Hủy hoặc hoàn trả', statuses: 'cancelled,returned' },
} as const
export type WorkGroup = keyof typeof WORK_GROUPS
/** Orders whose revenue is counted. */
export const COUNTED_STATUSES = 'completed,confirmed,processing'

export const orderListUrl = (from: string, to: string, filters: { channel?: string; status?: string } = {}): string => {
  const q = new URLSearchParams({ from, to })
  if (filters.channel) q.set('channel', filters.channel)
  if (filters.status) q.set('status', filters.status)
  return `/orders/list?${q}`
}

/** Whole days between a yyyy-mm-dd day and today in Vietnam. */
export const daysAgo = (iso: string): number => Math.max(0, Math.round((Date.parse(todayIso()) - Date.parse(iso)) / 86_400_000))
