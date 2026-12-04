// The header every returns screen shares (as in the team's V25 app): a task-style title, one line of context and the
// three steps of the return flow (import -> receive the parcel -> count every SKU) with the current one highlighted.
import clsx from 'clsx'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowRight, RefreshCw, Upload } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Button, PageHeader, buttonClass } from './ui'

export type FlowStep = 'import' | 'receive' | 'inspect' | null
const STEPS: { id: Exclude<FlowStep, null>; to: string; title: string; hint: string }[] = [
  { id: 'import', to: '/returns/import', title: 'Nhập dữ liệu', hint: 'CSV / Excel' },
  { id: 'receive', to: '/returns/receiving', title: 'Nhận kiện', hint: 'Chưa bóc, chưa kiểm' },
  { id: 'inspect', to: '/returns/inspection', title: 'Kiểm từng SKU', hint: 'Thực nhận & chất lượng' },
]

export function FlowSteps({ current }: { current: FlowStep }) {
  return (
    <nav aria-label="Tiến trình xử lý hàng hoàn" className="mb-6 grid gap-3 sm:grid-cols-3">
      {STEPS.map((s, i) => (
        <Link key={s.id} to={s.to} aria-current={current === s.id ? 'step' : undefined}
          className={clsx('flex items-center gap-3 rounded-xl border bg-white px-4 py-3 transition hover:border-brand-200', current === s.id ? 'border-brand-500 bg-brand-50' : 'border-ink-100')}>
          <span className={clsx('grid h-7 w-7 shrink-0 place-items-center rounded-full text-[13px] font-bold', current === s.id ? 'bg-brand-600 text-white' : 'bg-muted text-ink-700')}>{i + 1}</span>
          <span className="min-w-0 flex-1"><span className="block text-sm font-semibold text-ink-900">{s.title}</span><span className="block truncate text-xs text-ink-500">{s.hint}</span></span>
          <ArrowRight className="h-4 w-4 shrink-0 text-ink-300" aria-hidden />
        </Link>
      ))}
    </nav>
  )
}

export function FlowHeader({ title, subtitle, step = null, actions, steps = true }: { title: string; subtitle?: ReactNode; step?: FlowStep; actions?: ReactNode; steps?: boolean }) {
  const qc = useQueryClient()
  // like V25, every screen offers "import data" and a refresh, unless the screen passes its own actions
  const fallback = (
    <>
      {step !== 'import' && <Link to="/returns/import" className={buttonClass('primary')}><Upload className="h-4 w-4" aria-hidden />Nhập dữ liệu</Link>}
      <Button variant="secondary" aria-label="Làm mới dữ liệu" onClick={() => { void qc.invalidateQueries({ queryKey: ['returns'] }) }}><RefreshCw className="h-4 w-4" /></Button>
    </>
  )
  return (
    <>
      <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-ink-500">COMS FLOW / Quản lý hàng hoàn</div>
      <PageHeader title={title} subtitle={subtitle} actions={actions ?? fallback} />
      {steps && <FlowSteps current={step} />}
    </>
  )
}
