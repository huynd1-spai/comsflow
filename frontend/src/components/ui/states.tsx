import { useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Inbox, Info, RotateCw, XCircle } from 'lucide-react'
import type { ReactNode } from 'react'
import { ApiError } from '../../lib/api'
import { Button } from './Button'

/** Loading: a skeleton shaped like the content that is coming. */
export function Spinner({ label = 'Đang tải…', variant = 'table' }: { label?: string; variant?: 'table' | 'cards' | 'lines' }) {
  return (
    <div className="w-full py-2" role="status" aria-live="polite">
      <span className="sr-only">{label}</span>
      <div aria-hidden>
        {variant === 'cards' && <div className="mb-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <div key={i} className="rounded-xl border border-ink-100 bg-white p-5"><div className="skeleton h-3.5 w-24" /><div className="skeleton mt-3 h-8 w-32" /><div className="skeleton mt-3 h-3 w-20" /></div>)}</div>}
        <div className="space-y-3">
          {variant !== 'lines' && <div className="skeleton h-9 w-full" />}
          {(variant === 'lines' ? [0, 1, 2] : [0, 1, 2, 3, 4]).map((i) => (
            <div key={i} className="flex gap-4"><div className="skeleton h-4 w-1/5" /><div className="skeleton h-4 flex-1" /><div className="skeleton h-4 w-1/6" /></div>
          ))}
        </div>
      </div>
    </div>
  )
}

/** Error: says what happened in plain words and offers a retry when the failed thing is a data load. */
export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const qc = useQueryClient()
  if (!error) return null
  const e = error as ApiError
  const list = e instanceof ApiError ? e.errors : []
  // Without an explicit handler, retry whichever queries failed with exactly this error (never re-runs a save).
  const failed = onRetry ? [] : qc.getQueryCache().findAll().filter((q) => q.state.error === error)
  const retry = onRetry ?? (failed.length ? () => { failed.forEach((q) => void qc.refetchQueries({ queryKey: q.queryKey, exact: true })) } : undefined)
  return (
    <div className="rounded-lg border border-danger/25 bg-danger-bg/60 p-3 text-sm text-danger" role="alert">
      <div className="flex flex-wrap items-start gap-2">
        <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="font-medium">{e?.message ?? 'Có lỗi xảy ra.'}</div>
          {list.length > 0 && <ul className="mt-1 list-disc pl-5">{list.map((m) => <li key={m}>{m}</li>)}</ul>}
        </div>
        {retry && <Button type="button" size="sm" variant="secondary" onClick={retry}><RotateCw className="h-3.5 w-3.5" />Thử lại</Button>}
      </div>
    </div>
  )
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warning' | 'success' | 'danger'; children: ReactNode }) {
  const map = {
    info: ['border-info/20 bg-info-bg/50 text-info', Info], warning: ['border-warning/20 bg-warning-bg/60 text-warning', AlertTriangle],
    success: ['border-success/20 bg-success-bg/60 text-success', CheckCircle2], danger: ['border-danger/25 bg-danger-bg/60 text-danger', XCircle],
  } as const
  const [cls, Icon] = map[tone]
  return <div className={clsx('flex items-start gap-2 rounded-lg border p-3 text-sm', cls)}><Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /><div className="min-w-0 flex-1">{children}</div></div>
}

export function Empty({ children, action, title }: { children: ReactNode; action?: ReactNode; title?: string }) {
  return (
    <div className="flex flex-col items-center rounded-lg border border-dashed border-ink-200 bg-subtle px-6 py-8 text-center text-sm text-ink-500">
      <span className="mb-3 grid h-10 w-10 place-items-center rounded-full bg-white text-ink-300 shadow-sm"><Inbox className="h-5 w-5" strokeWidth={1.75} aria-hidden /></span>
      {title && <b className="mb-1 block text-ink-900">{title}</b>}
      <div className="max-w-md">{children}</div>
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
