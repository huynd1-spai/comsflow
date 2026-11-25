// BI module (Dashboard & Quản trị): API payload types, labels and small helpers.
// Shapes mirror backend/app/routers/bi.py and backend/app/services/bi*.py.
import { ApiError, session } from '../lib/api'
import { fmtNum, fmtVnd } from '../lib/format'

export type Unit = 'vnd' | 'count' | 'pct' | 'days' | 'units'
export type Tone = 'good' | 'bad' | 'neutral'
export type Severity = 'info' | 'warning' | 'danger'
export type Rag = 'green' | 'amber' | 'red' | 'none'

export interface Kpi {
  key: string; label: string; value: number | null; prev: number | null; unit: Unit; department: string; module: string
  good_direction: 'up' | 'down' | null; hint?: string; requires?: string
  delta_abs: number | null; delta_pct: number | null; trend: 'up' | 'down' | 'flat' | null; tone: Tone
}
export interface ModuleStatus { module: string; label: string; status: 'ok' | 'failed' | 'missing'; error: string | null; kpis: number; alerts: number; invalid: number; ms: number }
export interface AckInfo {
  id: number; module: string; code: string; fingerprint: string; severity: Severity; message: string; note: string
  snooze_until: string | null; acknowledged_by_name: string | null; acknowledged_at: string | null; revoked_at: string | null; expired: boolean; active: boolean
}
export interface AlertItem {
  severity: Severity; module: string; code: string; message: string; link: string | null; source: 'provider' | 'rule'; fingerprint: string
  department?: string | null; status: 'active' | 'acknowledged' | 'snoozed'; ack: AckInfo | null
}
export interface Dashboard {
  from: string; to: string; previous: { from: string; to: string } | null; kpi_count: number
  departments: { department: string; kpis: Kpi[] }[]
  alerts: { total: number; danger: number; warning: number; info: number; acknowledged: number; top: AlertItem[] }
  modules: ModuleStatus[]
  charts: { daily_revenue: ({ date: string; total: number } & Record<string, number | string>)[] | null }
  notes: string[]
}

export interface ScoreItem {
  id: string; department: string; kpi_key: string; month: string; target: number; target_max: number | null; direction: 'up' | 'down' | 'range'
  weight: number; owner_user_id: string | null; owner_name: string | null; note: string; version: number
  actual: number | null; attainment: number | null; attainment_capped: number | null; status: Rag; explain: string
  label: string; unit: Unit | ''; good_direction: 'up' | 'down' | null; module: string | null; kpi_found: boolean; target_text: string
}
export interface DeptScore { department: string; items: ScoreItem[]; score: number | null; status: Rag; scored: number; missing: number; weight_sum: number; explain: string }
export interface Thresholds { green_min: number; amber_min: number; cap: number }
export interface Scorecard {
  month: string; from: string; to: string; partial: boolean; thresholds: Thresholds; departments: DeptScore[]; overall: Omit<DeptScore, 'department' | 'items'>
  hidden_targets: number; modules: ModuleStatus[]; notes: string[]
}
export interface Target {
  id: string; department: string; kpi_key: string; month: string; target: number; target_max: number | null; direction: 'up' | 'down' | 'range'
  weight: number; owner_user_id: string | null; owner_name: string | null; note: string; version: number
}
export interface CatalogKpi { key: string; label: string; department: string; module: string; unit: Unit; good_direction: 'up' | 'down' | null }

export interface RuleResult { rule_id: string; name: string; kpi_key: string; mode: string; state: 'ok' | 'warn' | 'danger' | 'skipped' | 'disabled'; x: number | null; value: number | null; prev: number | null; reason: string; unit?: string }
export interface AlertsResponse { from: string; to: string; alerts: AlertItem[]; hidden_count: number; rules: RuleResult[]; modules: ModuleStatus[]; counts: Record<Severity, number> }
export interface Rule { id: string; name: string; kpi_key: string; mode: 'change_pct' | 'absolute'; operator: 'lt' | 'gt'; warn_threshold: number | null; danger_threshold: number | null; enabled: boolean; note: string; version: number }

export interface AuditRow { id: number; at: string | null; user_id: string | null; user_name: string | null; user_email: string | null; action: string; entity: string; entity_id: string; data: Record<string, unknown> }
export interface AuditPage { total: number; limit: number; offset: number; items: AuditRow[]; notice: string }
export interface AuditFacets { actions: string[]; prefixes: string[]; entities: string[]; users: { id: string; name: string }[] }

export interface ExportEntity { entity: string; label: string; access: 'bi' | 'finance'; columns: string[]; allowed: boolean }
export interface ExportCatalog { entities: ExportEntity[]; backup_allowed: boolean; backup_version: number }

export interface ImportPreview {
  entity: string; label: string; filename: string; digest: string; rows: number; columns: string[]; ignored_columns: string[]
  counts: { create: number; update: number; unchanged: number; error: number }
  items: { code: string; row: number; action: 'create' | 'update' | 'unchanged' | 'error'; changed: string[]; message?: string; skus_new?: number; skus_updated?: number; locations_new?: number }[]
  items_truncated: number; errors: { row: number; field: string; message: string }[]; errors_truncated: number; notes: string[]
}

export interface ApiKeyRow { id: string; name: string; prefix: string; display: string; scopes: string[]; status: 'active' | 'revoked' | 'expired'; created_by_name: string | null; created_at: string | null; last_used_at: string | null; revoked_at: string | null; expires_at: string | null }
export interface ApiKeysResponse { keys: ApiKeyRow[]; scopes: { scope: string; label: string }[]; rate_limit: { requests: number; per_seconds: number } }

export const DEPARTMENTS = ['Kinh doanh', 'Marketing', 'Kho vận', 'Hàng hoàn', 'Sản xuất', 'Tài chính', 'Vận hành chung']
export const SEVERITY_LABEL: Record<Severity, string> = { danger: 'Nghiêm trọng', warning: 'Cảnh báo', info: 'Lưu ý' }
export const SEVERITY_TONE: Record<Severity, 'red' | 'amber' | 'blue'> = { danger: 'red', warning: 'amber', info: 'blue' }
export const RAG_LABEL: Record<Rag, string> = { green: 'Đạt', amber: 'Gần đạt', red: 'Chưa đạt', none: 'Chưa có dữ liệu' }
export const RAG_TONE: Record<Rag, 'green' | 'amber' | 'red' | 'gray'> = { green: 'green', amber: 'amber', red: 'red', none: 'gray' }
export const DIRECTION_LABEL = { up: 'Càng cao càng tốt', down: 'Càng thấp càng tốt', range: 'Trong khoảng' } as const
export const MODULE_NAME: Record<string, string> = { finance_orders: 'Tài chính & Đơn hàng', orders: 'Đơn hàng', finance: 'Tài chính', master: 'Dữ liệu gốc', wms: 'Kho vận', marketing: 'Marketing', returns: 'Hàng hoàn', production: 'Sản xuất', bi: 'Quy tắc BI' }

/** Format a KPI value. Convention shared with the providers: unit "pct" values are percentage numbers (12.5 = 12,5%). */
export function fmtKpi(v: number | null | undefined, unit: string): string {
  if (v == null) return 'Chưa có dữ liệu'
  if (unit === 'vnd') return fmtVnd(v)
  if (unit === 'pct') return `${v.toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`
  if (unit === 'days') return `${v.toLocaleString('vi-VN', { maximumFractionDigits: 1 })} ngày`
  return Number.isInteger(v) ? fmtNum(v) : v.toLocaleString('vi-VN', { maximumFractionDigits: 2 })
}

export const fmtDateTime = (iso: string | null | undefined): string => {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('vi-VN')
}

export const currentMonth = (): string => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}` }
export const prevMonth = (m: string): string => {
  const [y, mo] = m.split('-').map(Number)
  const d = new Date(y, mo - 2, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

/** Download an authenticated file (the JWT cannot go through a plain <a href>). Throws ApiError with the server message. */
export async function downloadFile(path: string, query: Record<string, string | number | boolean | undefined> = {}, fallbackName = 'download'): Promise<void> {
  const url = new URL(`/api${path}`, window.location.origin)
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== '') url.searchParams.set(k, String(v))
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  const res = await fetch(url, { headers })
  if (!res.ok) {
    let detail: unknown = null
    try { detail = (await res.json() as { detail?: unknown }).detail } catch { /* not json */ }
    const msg = typeof detail === 'string' ? detail : detail && typeof detail === 'object' && 'message' in detail ? String((detail as { message: unknown }).message) : `Lỗi ${res.status}`
    throw new ApiError(res.status, msg, detail)
  }
  const cd = res.headers.get('content-disposition') ?? ''
  const name = /filename="?([^";]+)"?/.exec(cd)?.[1] ?? fallbackName
  const blob = await res.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}
