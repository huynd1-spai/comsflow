import clsx from 'clsx'
import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { InfoTip } from './Tooltip'

export function Card({ title, description, actions, children, className, padded = true }:
  { title?: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={clsx('min-w-0 rounded-xl border border-ink-100 bg-white shadow-sm', className)}>
      {(title || actions) && (
        <header className="flex min-h-15 flex-wrap items-center justify-between gap-3 border-b border-ink-100 px-4 py-3 sm:px-5">
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-ink-900">{title}</h2>
            {description && <p className="mt-0.5 text-[13px] text-ink-500">{description}</p>}
          </div>
          {actions && <div className="flex max-w-full flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={padded ? 'p-4 sm:p-5' : title || actions ? 'rounded-b-[11px]' : 'rounded-[11px]'}>{children}</div>
    </section>
  )
}

export interface StatProps {
  label: string
  value: ReactNode
  unit?: string
  sub?: ReactNode
  tone?: 'good' | 'bad' | 'neutral'
  icon?: LucideIcon
  /** What the number means, its unit and what is counted. Shown behind the "i". */
  info?: ReactNode
  /** Makes the whole card open the list behind the number. */
  href?: string
  onClick?: () => void
}

/** KPI card. */
export function Stat({ label, value, unit, sub, tone, icon: Icon, info, href, onClick }: StatProps) {
  const clickable = !!(href || onClick)
  const hit = 'absolute inset-0 rounded-xl'
  const hitLabel = `${label}: ${typeof value === 'string' || typeof value === 'number' ? value : ''}. Xem danh sách`
  return (
    <div className={clsx('relative min-w-0 rounded-xl border border-ink-100 bg-white p-5 shadow-sm transition', clickable && 'hover:border-brand-500 hover:shadow-md')}>
      {href && <a href={href} target="_blank" rel="noopener" onClick={onClick} className={hit} aria-label={`${hitLabel} (mở ở tab mới)`} />}
      {!href && onClick && <button type="button" onClick={onClick} className={hit} aria-label={hitLabel} />}
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-1">
          <span className="text-[13px] font-medium leading-5 text-ink-500">{label}</span>
          {info && <InfoTip label={label}>{info}</InfoTip>}
        </div>
        {Icon && <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-brand-50 text-brand-500"><Icon className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden /></span>}
      </div>
      <div className={clsx('num mt-2 text-[28px] font-bold leading-9 tracking-tight [overflow-wrap:anywhere]', tone === 'good' ? 'text-success' : tone === 'bad' ? 'text-danger' : 'text-ink-900')}>
        {value}{unit && <span className="ml-1.5 text-[13px] font-medium tracking-normal text-ink-500">{unit}</span>}
      </div>
      {sub && <div className="mt-1 text-[13px] text-ink-500">{sub}</div>}
    </div>
  )
}
