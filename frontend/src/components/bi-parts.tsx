import clsx from 'clsx'
import { ArrowDownRight, ArrowRight, ArrowUpRight, CheckCircle2, CircleSlash, XCircle } from 'lucide-react'
import { Badge, InfoTip } from './ui'
import { MODULE_NAME, RAG_LABEL, RAG_TONE, SEVERITY_LABEL, SEVERITY_TONE, fmtKpi, type Kpi, type ModuleStatus, type Rag, type Severity } from './bi-model'

const TONE_TEXT = { good: 'text-emerald-600', bad: 'text-rose-600', neutral: 'text-ink-500' } as const

export const SeverityBadge = ({ severity }: { severity: Severity }) => <Badge tone={SEVERITY_TONE[severity]}>{SEVERITY_LABEL[severity]}</Badge>
export const RagBadge = ({ status }: { status: Rag }) => <Badge tone={RAG_TONE[status]}>{RAG_LABEL[status]}</Badge>
export const moduleName = (m: string): string => MODULE_NAME[m] ?? m

/** Arrow + % vs the previous period. Colour says good/bad for THIS KPI (a rising cost is red); words repeat it for non-colour users. */
export function TrendChip({ kpi }: { kpi: Kpi }) {
  if (kpi.trend == null || kpi.value == null) return <span className="text-xs text-ink-500">Chưa có kỳ trước để so sánh</span>
  const Icon = kpi.trend === 'up' ? ArrowUpRight : kpi.trend === 'down' ? ArrowDownRight : ArrowRight
  const word = kpi.trend === 'flat' ? 'Ổn định' : kpi.trend === 'up' ? 'Tăng' : 'Giảm'
  const verdict = kpi.tone === 'good' ? ' (tốt)' : kpi.tone === 'bad' ? ' (xấu)' : ''
  const pct = kpi.delta_pct == null ? '' : ` ${kpi.delta_pct > 0 ? '+' : ''}${kpi.delta_pct.toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`
  return (
    <span className={clsx('inline-flex items-center gap-1 text-xs font-medium', TONE_TEXT[kpi.tone])} title={kpi.prev != null ? `Kỳ trước: ${fmtKpi(kpi.prev, kpi.unit)}` : undefined}>
      <Icon className="h-3.5 w-3.5" aria-hidden />
      <span>{word}{pct}{verdict}</span>
      <span className="sr-only">so với kỳ trước {kpi.prev != null ? fmtKpi(kpi.prev, kpi.unit) : ''}</span>
    </span>
  )
}

export function KpiCard({ kpi }: { kpi: Kpi }) {
  return (
    <div className="rounded-xl border border-ink-100 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1 text-[13px] font-medium text-ink-500"><span>{kpi.label}</span>{kpi.hint && <InfoTip label={kpi.label}>{kpi.hint}</InfoTip>}</div>
        <span className="shrink-0 rounded bg-ink-50 px-1.5 py-0.5 text-[10px] text-ink-500">{moduleName(kpi.module)}</span>
      </div>
      <div className={clsx('num mt-2 text-[28px] font-bold leading-9 tracking-tight [overflow-wrap:anywhere]', kpi.value == null ? '!text-base !font-medium text-ink-500' : 'text-ink-900')}>{fmtKpi(kpi.value, kpi.unit)}</div>
      <div className="mt-1"><TrendChip kpi={kpi} /></div>
    </div>
  )
}

/** Which providers answered, failed (with the error text) or do not exist yet. */
export function ModuleChips({ modules }: { modules: ModuleStatus[] }) {
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Trạng thái nguồn dữ liệu của các phân hệ">
      {modules.map((m) => {
        const Icon = m.status === 'ok' ? CheckCircle2 : m.status === 'failed' ? XCircle : CircleSlash
        const tone = m.status === 'ok' ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : m.status === 'failed' ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-ink-100 bg-ink-50 text-ink-500'
        const text = m.status === 'ok' ? `${m.kpis} chỉ số · ${m.alerts} cảnh báo` : m.status === 'failed' ? 'Lỗi' : 'Chưa có dữ liệu KPI'
        return (
          <li key={m.module} className={clsx('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs', tone)} title={m.error ?? undefined}>
            <Icon className="h-3.5 w-3.5" aria-hidden /><span className="font-medium">{moduleName(m.module)}</span><span>{text}</span>
            {m.invalid > 0 && <span className="text-amber-700">· {m.invalid} dòng sai định dạng</span>}
          </li>
        )
      })}
    </ul>
  )
}

export function ProgressBar({ value, status }: { value: number | null; status: Rag }) {
  const color = status === 'green' ? 'bg-emerald-500' : status === 'amber' ? 'bg-amber-400' : status === 'red' ? 'bg-rose-500' : 'bg-ink-300'
  const w = value == null ? 0 : Math.max(0, Math.min(100, value))
  return (
    <div className="h-2 w-24 overflow-hidden rounded-full bg-ink-100" role="img" aria-label={value == null ? 'Chưa có dữ liệu' : `Đạt ${value.toFixed(0)}%`}>
      <div className={clsx('h-full rounded-full', color)} style={{ width: `${w}%` }} />
    </div>
  )
}
