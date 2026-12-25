import clsx from 'clsx'
import { Search, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { usePeriodState } from '../../context/PeriodContext'
import { monthEnd, monthStart, shiftIso, todayIso } from '../../lib/format'

/** White strip holding the filters of the block below it. */
export function FilterBar({ children, label = 'Bộ lọc', className }: { children: ReactNode; label?: string; className?: string }) {
  return <div role="group" aria-label={label} className={clsx('flex flex-wrap items-center gap-3 rounded-xl border border-ink-100 bg-white px-4 py-3 shadow-sm', className)}>{children}</div>
}

export function SearchInput({ value, onChange, label, placeholder, className }:
  { value: string; onChange: (v: string) => void; label: string; placeholder?: string; className?: string }) {
  return (
    <div className={clsx('relative', className)}>
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-300" aria-hidden />
      <input type="search" className="!pl-9 !pr-9 [&::-webkit-search-cancel-button]:hidden" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={label} />
      {value && <button type="button" onClick={() => onChange('')} aria-label="Xóa từ khóa" className="absolute right-1.5 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-md text-ink-500 hover:bg-muted"><X className="h-3.5 w-3.5" aria-hidden /></button>}
    </div>
  )
}

export function PeriodPicker() {
  const { from, to, set } = usePeriodState()
  const presets: [string, () => [string, string]][] = [
    ['Tháng này', () => [monthStart(), monthEnd()]],
    ['Tháng trước', () => { const last = shiftIso(monthStart(), -1); return [monthStart(last), monthEnd(last)] }],
    ['7 ngày', () => [shiftIso(todayIso(), -6), todayIso()]],
  ]
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <div className="flex items-center gap-1.5">
        <input type="date" className="!w-[150px] max-sm:!w-[142px]" value={from} max={to} onChange={(e) => e.target.value && set({ from: e.target.value, to })} aria-label="Từ ngày" />
        <span className="text-ink-500">–</span>
        <input type="date" className="!w-[150px] max-sm:!w-[142px]" value={to} min={from} onChange={(e) => e.target.value && set({ from, to: e.target.value })} aria-label="Đến ngày" />
      </div>
      <div className="flex rounded-lg bg-muted p-1" role="group" aria-label="Chọn nhanh kỳ">
        {presets.map(([label, fn]) => {
          const [a, b] = fn()
          const on = a === from && b === to
          return <button key={label} type="button" aria-pressed={on} onClick={() => set({ from: a, to: b })} className={clsx('min-h-8 whitespace-nowrap rounded-md px-3 text-[13px] font-medium transition max-md:min-h-9', on ? 'bg-white text-brand-700 shadow-sm' : 'text-ink-700 hover:text-ink-900')}>{label}</button>
        })}
      </div>
    </div>
  )
}
