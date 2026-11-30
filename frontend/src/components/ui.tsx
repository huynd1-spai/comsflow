import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Info, Loader2, X } from 'lucide-react'
import { useEffect, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { ApiError } from '../lib/api'
import { usePeriod } from '../context/PeriodContext'
import { monthEnd, monthStart } from '../lib/format'

export function Button({ variant = 'primary', size = 'md', loading, className, children, disabled, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger'; size?: 'sm' | 'md'; loading?: boolean }) {
  const base = 'inline-flex items-center justify-center gap-2 rounded-lg font-medium transition disabled:cursor-not-allowed disabled:opacity-50'
  const sizes = { sm: 'min-h-8 px-3 py-1.5 text-xs', md: 'min-h-9 px-3.5 py-1.5 text-sm' }
  const variants = {
    primary: 'bg-brand-500 text-white shadow-sm hover:bg-brand-600',
    secondary: 'border border-ink-200 bg-white text-ink-700 shadow-sm hover:bg-ink-50 hover:text-ink-900',
    ghost: 'text-ink-700 hover:bg-ink-100',
    danger: 'bg-rose-600 text-white shadow-sm hover:bg-rose-700',
  }
  // A button used as a tab or on/off filter shows its state with a soft orange tint, so solid orange stays for actions.
  const selected = rest.role === 'tab' ? rest['aria-selected'] : rest['aria-pressed']
  const look = selected === undefined ? variants[variant]
    : selected === true || selected === 'true' ? 'border border-brand-200 bg-brand-50 font-semibold text-brand-700'
    : 'border border-ink-200 bg-white text-ink-500 hover:bg-ink-50 hover:text-ink-900'
  return (
    <button className={clsx(base, sizes[size], look, className)} disabled={disabled || loading} {...rest}>
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  )
}

export function Card({ title, actions, children, className, padded = true }:
  { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={clsx('min-w-0 rounded-xl border border-ink-100 bg-white shadow-sm', className)}>
      {(title || actions) && (
        <header className="flex min-h-13 flex-wrap items-center justify-between gap-2 border-b border-ink-100 px-5 py-2.5">
          <h2 className="text-sm font-semibold text-ink-900">{title}</h2>
          <div className="flex max-w-full flex-wrap items-center gap-2">{actions}</div>
        </header>
      )}
      <div className={padded ? 'p-4 sm:p-5' : title || actions ? 'rounded-b-[11px]' : 'rounded-[11px]'}>{children}</div>
    </section>
  )
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-ink-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-ink-500">{subtitle}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">{actions}</div>
    </div>
  )
}

export function Field({ label, hint, children, className }: { label: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={clsx('field block', className)}>
      <span>{label}</span>
      {children}
      {hint && <small className="mt-1 block text-xs text-ink-500">{hint}</small>}
    </label>
  )
}

export function Badge({ tone = 'gray', children }: { tone?: 'gray' | 'green' | 'amber' | 'red' | 'blue' | 'brand'; children: ReactNode }) {
  const tones = {
    gray: 'bg-ink-50 text-ink-700 ring-ink-200', green: 'bg-emerald-50 text-emerald-700 ring-emerald-200', amber: 'bg-amber-50 text-amber-800 ring-amber-200',
    red: 'bg-rose-50 text-rose-700 ring-rose-200', blue: 'bg-sky-50 text-sky-700 ring-sky-200', brand: 'bg-brand-50 text-brand-700 ring-brand-200',
  }
  return <span className={clsx('inline-flex items-center whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset', tones[tone])}>{children}</span>
}

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: 'good' | 'bad' | 'neutral' }) {
  return (
    <div className="rounded-xl border border-ink-100 bg-white p-4 shadow-sm">
      <div className="text-[13px] font-medium text-ink-500">{label}</div>
      <div className={clsx('num mt-2 text-2xl font-semibold leading-tight tracking-tight [overflow-wrap:anywhere]', tone === 'good' ? 'text-emerald-600' : tone === 'bad' ? 'text-rose-600' : 'text-ink-900')}>{value}</div>
      {sub && <div className="mt-1.5 text-xs text-ink-500">{sub}</div>}
    </div>
  )
}

export function Spinner({ label = 'Đang tải…' }: { label?: string }) {
  return <div className="flex items-center gap-2 py-8 text-sm text-ink-500"><Loader2 className="h-4 w-4 animate-spin" />{label}</div>
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null
  const e = error as ApiError
  const list = e instanceof ApiError ? e.errors : []
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800" role="alert">
      <div className="flex items-start gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <div className="flex-1">
          <div>{e?.message ?? 'Có lỗi xảy ra.'}</div>
          {list.length > 0 && <ul className="mt-1 list-disc pl-5">{list.map((m) => <li key={m}>{m}</li>)}</ul>}
        </div>
        {onRetry && <Button size="sm" variant="secondary" onClick={onRetry}>Thử lại</Button>}
      </div>
    </div>
  )
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warning' | 'success' | 'danger'; children: ReactNode }) {
  const map = {
    info: ['border-sky-200 bg-sky-50 text-sky-900', Info], warning: ['border-amber-200 bg-amber-50 text-amber-900', AlertTriangle],
    success: ['border-emerald-200 bg-emerald-50 text-emerald-900', CheckCircle2], danger: ['border-rose-200 bg-rose-50 text-rose-900', AlertTriangle],
  } as const
  const [cls, Icon] = map[tone]
  return <div className={clsx('flex items-start gap-2 rounded-lg border p-3 text-sm', cls)}><Icon className="mt-0.5 h-4 w-4 shrink-0" /><div className="flex-1">{children}</div></div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-ink-200 bg-ink-50/60 p-8 text-center text-sm text-ink-500">{children}</div>
}

export function Modal({ open, title, onClose, children, wide, footer }:
  { open: boolean; title: string; onClose: () => void; children: ReactNode; wide?: boolean; footer?: ReactNode }) {
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink-900/45 p-4 sm:p-8" role="dialog" aria-modal="true" aria-label={title}>
      <div className={clsx('w-full rounded-2xl border border-ink-100 bg-white shadow-xl', wide ? 'max-w-4xl' : 'max-w-xl')}>
        <header className="flex items-center justify-between gap-3 border-b border-ink-100 px-5 py-3.5">
          <h3 className="text-base font-semibold text-ink-900">{title}</h3>
          <button onClick={onClose} className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-ink-500 hover:bg-ink-100 hover:text-ink-900" aria-label="Đóng"><X className="h-4 w-4" /></button>
        </header>
        <div className="p-5">{children}</div>
        {footer && <footer className="flex flex-wrap justify-end gap-2 rounded-b-2xl border-t border-ink-100 bg-ink-50/60 px-5 py-3">{footer}</footer>}
      </div>
    </div>
  )
}

/** Table with right-aligned numeric columns; keeps markup consistent across pages. */
export function Table({ head, children, className }: { head: { label: string; right?: boolean; className?: string }[]; children: ReactNode; className?: string }) {
  return (
    <div className={clsx('scroll-thin overflow-x-auto rounded-[inherit]', className)}>
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-ink-100 bg-ink-50 text-xs text-ink-500">
            {head.map((h) => <th key={h.label} className={clsx('whitespace-nowrap px-3 py-2.5 font-medium first:pl-5 last:pr-5', h.right ? 'text-right' : 'text-left', h.className)}>{h.label}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-ink-100 [&>tr:not([class*='bg-']):hover]:bg-ink-50/70">{children}</tbody>
      </table>
    </div>
  )
}
export const Td = ({ children, right, className }: { children?: ReactNode; right?: boolean; className?: string }) =>
  <td className={clsx('px-3 py-2.5 first:pl-5 last:pr-5', right && 'num text-right', className)}>{children}</td>

export function PeriodPicker() {
  const { from, to, set } = usePeriod()
  const presets: [string, () => [string, string]][] = [
    ['Tháng này', () => [monthStart(), monthEnd()]],
    ['Tháng trước', () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return [monthStart(d), monthEnd(d)] }],
    ['7 ngày', () => { const e = new Date(); const s = new Date(); s.setDate(e.getDate() - 6); return [s.toISOString().slice(0, 10), e.toISOString().slice(0, 10)] }],
  ]
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex items-center gap-1">
        <input type="date" className="!h-8 !w-[134px] !px-2.5 !py-0 !text-xs" value={from} max={to} onChange={(e) => e.target.value && set({ from: e.target.value, to })} aria-label="Từ ngày" />
        <span className="text-ink-300">–</span>
        <input type="date" className="!h-8 !w-[134px] !px-2.5 !py-0 !text-xs" value={to} min={from} onChange={(e) => e.target.value && set({ from, to: e.target.value })} aria-label="Đến ngày" />
      </div>
      <div className="hidden rounded-lg bg-ink-100 p-0.5 sm:flex" role="group" aria-label="Chọn nhanh kỳ">
        {presets.map(([label, fn]) => {
          const [a, b] = fn()
          const on = a === from && b === to
          return <button key={label} type="button" aria-pressed={on} onClick={() => set({ from: a, to: b })} className={clsx('h-7 whitespace-nowrap rounded-md px-2.5 text-xs font-medium transition', on ? 'bg-white text-ink-900 shadow-sm' : 'text-ink-500 hover:text-ink-900')}>{label}</button>
        })}
      </div>
    </div>
  )
}

export function ChannelBadge({ channel }: { channel: string }) {
  const tone = channel === 'tiktok' ? 'blue' : channel === 'shopee' ? 'brand' : channel === 'retail' ? 'green' : 'gray'
  const label = ({ tiktok: 'TikTok', shopee: 'Shopee', retail: 'Bán lẻ', all: 'Tất cả', global: 'Chung' } as Record<string, string>)[channel] ?? channel
  return <Badge tone={tone}>{label}</Badge>
}
