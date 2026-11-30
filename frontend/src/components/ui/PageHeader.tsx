import { CalendarRange } from 'lucide-react'
import type { ReactNode } from 'react'
import { usePeriodInUse } from '../../context/PeriodContext'
import { FilterBar, PeriodPicker } from './Filters'

/**
 * First row of every screen: title and one line of context, actions on the right. When the screen reads the shared
 * reporting period, its filter appears right below (and only then).
 */
export function PageHeader({ title, subtitle, actions, filters }: { title: string; subtitle?: ReactNode; actions?: ReactNode; filters?: ReactNode }) {
  const periodInUse = usePeriodInUse()
  return (
    <div className="mb-6 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-72">
          <h1 className="text-[26px] font-bold leading-9 tracking-tight text-ink-900">{title}</h1>
          {subtitle && <p className="mt-1 max-w-3xl text-sm text-ink-500">{subtitle}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {(periodInUse || filters) && (
        <FilterBar label={periodInUse ? 'Kỳ và phạm vi dữ liệu' : 'Bộ lọc'}>
          {periodInUse && <>
            <span className="flex items-center gap-2 text-[13px] font-semibold text-ink-700"><CalendarRange className="h-4 w-4 text-ink-300" aria-hidden />Kỳ dữ liệu</span>
            <PeriodPicker />
          </>}
          {filters}
        </FilterBar>
      )}
    </div>
  )
}
