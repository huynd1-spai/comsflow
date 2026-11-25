// Production module: shared small components and hooks.
import { useQuery } from '@tanstack/react-query'
import { Badge, Notice } from './ui'
import { useAuth } from '../context/AuthContext'
import { get } from '../lib/api'
import {
  FORECAST_LABEL, FORECAST_TONE, ORDER_STATUS_LABEL, ORDER_STATUS_TONE,
  type ForecastStatus, type Lookups, type OrderStatus,
} from './production-model'

export function OrderStatusBadge({ status }: { status: OrderStatus }) {
  return <Badge tone={ORDER_STATUS_TONE[status] ?? 'gray'}>{ORDER_STATUS_LABEL[status] ?? status}</Badge>
}

export function ForecastBadge({ status }: { status: ForecastStatus }) {
  return <Badge tone={FORECAST_TONE[status]}>{FORECAST_LABEL[status]}</Badge>
}

export function useCanWrite(): boolean {
  const { workspace } = useAuth()
  return !!workspace?.can.modules.production.write
}

export function ReadOnlyNotice() {
  const canWrite = useCanWrite()
  if (canWrite) return null
  return <Notice tone="info">Bạn chỉ có quyền xem: không tạo, sửa hay ghi nhận được dữ liệu sản xuất.</Notice>
}

/** Suppliers (Master Data > Đối tác loại NCC), warehouses, products and workspace parameters. */
export function useLookups() {
  return useQuery({ queryKey: ['production', 'lookups'], queryFn: () => get<Lookups>('/production/lookups'), staleTime: 30_000 })
}

export const ymd = (d: Date): string => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const today = (): string => ymd(new Date())
export const addDays = (iso: string, n: number): string => { const d = new Date(`${iso}T00:00:00`); d.setDate(d.getDate() + n); return ymd(d) }

/** Parses an integer text field; '' -> NaN so callers can reject it. */
export const toInt = (s: string): number => (s.trim() === '' ? NaN : Math.round(Number(s.replace(/\./g, '').replace(',', '.'))))
