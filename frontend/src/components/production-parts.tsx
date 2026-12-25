// Production module: shared small components and hooks.
import { useQuery } from '@tanstack/react-query'
import { Download, ImageOff } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { ApiError, get, session } from '../lib/api'
import { FLAG_TONE, type Forecast, type Lookups, type Permissions } from './production-model'
import { Badge, Button, ErrorBox, Modal, Notice } from './ui'

/** Suppliers, today (Vietnam time) and what the signed-in role may do. The server re-checks every write. */
export function useLookups() {
  return useQuery({ queryKey: ['production', 'lookups'], queryFn: () => get<Lookups>('/production/lookups'), staleTime: 30_000 })
}

const NONE: Permissions = { plan: false, order: false, archive: false, receive: false, admin: false }
export function usePermissions(): Permissions {
  return useLookups().data?.permissions ?? NONE
}

/** Write access to the shared stock ledger (module matrix), used by the "Sổ kho ERP" page. */
export function useCanWrite(): boolean {
  const { workspace } = useAuth()
  return !!workspace?.can.modules.production.write
}

export function ReadOnlyNotice({ need }: { need?: keyof Permissions }) {
  const canWrite = useCanWrite()
  const perms = useLookups().data?.permissions
  const allowed = need ? !!perms?.[need] : canWrite
  if (allowed || (need && !perms)) return null
  return <Notice tone="info">Bạn chỉ có quyền xem phần này: vai trò hiện tại không được tạo, sửa hay ghi nhận.</Notice>
}

export function FlagBadge({ forecast }: { forecast: Pick<Forecast, 'flag' | 'flag_label'> }) {
  return <Badge tone={FLAG_TONE[forecast.flag] ?? 'gray'}>{forecast.flag_label}</Badge>
}
const PRIORITY_CLASS: Record<string, string> = { 'THƯỜNG': 'p-normal', 'ƯU TIÊN': 'p-high', 'CẤP BÁCH': 'p-urgent' }
/** Same look in lists, selects' legend, detail and print: a labelled, bordered badge (colour is never the only signal). */
export function PriorityBadge({ value }: { value: string }) {
  return <span className={`badge-priority ${PRIORITY_CLASS[value] ?? 'p-normal'}`}>{value}</span>
}
export function DeliveryBadge({ status, cancelled }: { status: string; cancelled?: boolean }) {
  const tone = cancelled ? 'gray' : status === 'Đã giao đủ' || status === 'Hoàn tất có duyệt' ? 'green' : status === 'Đã giao vượt' ? 'blue' : status === 'Đã giao một phần' ? 'brand' : 'amber'
  return <Badge tone={tone}>{status}</Badge>
}

export function Progress({ percent }: { percent: number }) {
  return (
    <div className="min-w-24">
      <div className="h-1.5 overflow-hidden rounded-full bg-ink-100"><div className="h-full rounded-full bg-brand-500" style={{ width: `${Math.min(100, percent)}%` }} /></div>
      <div className="num text-xs text-ink-500">{Math.round(percent)}%</div>
    </div>
  )
}

export const ymd = (d: Date): string => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const today = (): string => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Ho_Chi_Minh' }).format(new Date())
export const addDays = (iso: string, n: number): string => { const d = new Date(`${iso}T00:00:00`); d.setDate(d.getDate() + n); return ymd(d) }
/** Parses an integer text field; '' -> NaN so callers can reject it. */
export const toInt = (s: string): number => (s.trim() === '' ? NaN : Math.round(Number(s.replace(/\./g, '').replace(',', '.'))))

// ---------------------------------------------------------------- authenticated files (the API needs headers, so no plain <a>/<img> links)

async function fetchBlob(path: string, query?: Record<string, string | boolean | undefined>): Promise<Blob> {
  const url = new URL(`/api${path}`, window.location.origin)
  for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined && v !== '') url.searchParams.set(k, String(v))
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  const res = await fetch(url, { headers })
  if (!res.ok) {
    const body = await res.json().catch(() => null) as { detail?: { message?: string } | string } | null
    const detail = body?.detail
    throw new ApiError(res.status, typeof detail === 'string' ? detail : detail?.message ?? `Lỗi ${res.status}`, detail)
  }
  return res.blob()
}

export async function saveFile(path: string, filename: string, query?: Record<string, string | boolean | undefined>): Promise<void> {
  const url = URL.createObjectURL(await fetchBlob(path, query))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function ExportButtons({ kind, query, label = 'Xuất' }: { kind: string; query?: Record<string, string | boolean | undefined>; label?: string }) {
  const [error, setError] = useState<unknown>(null)
  const run = (format: 'csv' | 'xlsx') => { setError(null); saveFile(`/production/export/${kind}`, `comsflow-${kind}.${format}`, { ...query, format }).catch(setError) }
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <Button type="button" size="sm" variant="secondary" onClick={() => run('xlsx')}><Download className="h-3.5 w-3.5" />{label} Excel</Button>
      <Button type="button" size="sm" variant="secondary" onClick={() => run('csv')}>CSV</Button>
      <ErrorBox error={error} />
    </span>
  )
}

/** Object URL of an authenticated image; null while loading or when it fails. */
export function useAuthImage(path: string | null | undefined): string | null {
  const q = useQuery({ queryKey: ['production', 'image', path], enabled: !!path, staleTime: 5 * 60_000, gcTime: 5 * 60_000, queryFn: () => fetchBlob(path!) })
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!q.data) { setUrl(null); return }
    const u = URL.createObjectURL(q.data)
    setUrl(u)
    return () => URL.revokeObjectURL(u)
  }, [q.data])
  return url
}

export function ProductThumb({ url, source, label }: { url: string | null | undefined; source?: string; label: string }) {
  const src = useAuthImage(url)
  const [zoom, setZoom] = useState(false)
  if (!url) return <span className="inline-flex h-10 w-10 items-center justify-center rounded-lg bg-ink-50 text-ink-300" title="Chưa có ảnh"><ImageOff className="h-4 w-4" aria-label="Chưa có ảnh" /></span>
  return (
    <>
      <button type="button" onClick={() => setZoom(true)} className="relative block h-10 w-10 overflow-hidden rounded-lg border border-ink-100 bg-ink-50" aria-label={`Phóng to ảnh ${label}`} title={source === 'common' ? 'Ảnh chung của mã' : 'Ảnh màu'}>
        {src && <img src={src} alt={label} className="h-full w-full object-cover" />}
        {source === 'common' && <span className="absolute inset-x-0 bottom-0 bg-ink-900/60 text-[8px] leading-3 text-white">Ảnh chung</span>}
      </button>
      <Modal open={zoom} title={label} onClose={() => setZoom(false)}>{src && <img src={src} alt={label} className="mx-auto max-h-[70vh]" />}</Modal>
    </>
  )
}

/** Horizontal bars: label, value, share. Used by the share / pending reports. */
export function Bars({ rows, onPick, picked }: { rows: { key: string; label: string; value: number; share?: number }[]; onPick?: (key: string) => void; picked?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  return (
    <ul className="space-y-1.5">
      {rows.map((r) => (
        <li key={r.key}>
          <button type="button" disabled={!onPick} onClick={() => onPick?.(r.key)} aria-pressed={picked === r.key}
            className={`w-full rounded-lg px-2 py-1 text-left ${picked === r.key ? 'bg-brand-50' : onPick ? 'hover:bg-ink-50' : ''}`}>
            <span className="flex justify-between gap-2 text-sm"><b className="truncate">{r.label}</b><span className="num shrink-0">{new Intl.NumberFormat('vi-VN').format(r.value)}{r.share !== undefined && ` · ${r.share.toFixed(1).replace('.', ',')}%`}</span></span>
            <span className="mt-0.5 block h-1.5 rounded-full bg-ink-100"><span className="block h-full rounded-full bg-brand-500" style={{ width: `${(r.value / max) * 100}%` }} /></span>
          </button>
        </li>
      ))}
    </ul>
  )
}
