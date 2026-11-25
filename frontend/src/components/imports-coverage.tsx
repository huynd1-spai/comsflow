import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Badge, Card, ChannelBadge, ErrorBox, Notice, Spinner } from './ui'
import { usePeriod } from '../context/PeriodContext'
import { get } from '../lib/api'
import { fmtDate, fmtPct } from '../lib/format'
import type { CoverageResponse } from './imports-types'

/** Compress sorted ISO days into "dd/mm – dd/mm" ranges so a long gap stays readable. */
function ranges(days: string[]): string[] {
  const out: string[] = []
  let start = '', prev = ''
  const next = (d: string) => { const t = new Date(`${d}T00:00:00Z`); t.setUTCDate(t.getUTCDate() + 1); return t.toISOString().slice(0, 10) }
  const flush = () => { if (start) out.push(start === prev ? fmtDate(start) : `${fmtDate(start)} – ${fmtDate(prev)}`) }
  for (const d of days) {
    if (start && next(prev) === d) { prev = d; continue }
    flush(); start = d; prev = d
  }
  flush()
  return out
}

export default function ImportCoverage() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['imports', 'coverage', from, to], queryFn: () => get<CoverageResponse>('/imports/coverage', { date_from: from, date_to: to }) })
  return (
    <Card title={`Độ phủ dữ liệu theo ngày (${fmtDate(from)} → ${fmtDate(to)})`}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data && (
        <div className="space-y-4">
          {Object.entries(q.data).map(([ch, c]) => {
            const ratio = c.days ? c.covered / c.days : 0
            const missingCount = c.days - c.covered
            return (
              <div key={ch}>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <ChannelBadge channel={ch} />
                  <span className="num font-medium">{c.covered}/{c.days} ngày có dữ liệu</span>
                  <span className="text-ink-500">({fmtPct(ratio, 0)})</span>
                  {missingCount === 0 && <Badge tone="green">Đủ</Badge>}
                </div>
                <div className="mt-1 h-2 overflow-hidden rounded-full bg-ink-100" role="progressbar" aria-valuenow={c.covered} aria-valuemin={0} aria-valuemax={c.days} aria-label={`Độ phủ ${ch}`}>
                  <div className={ratio >= 1 ? 'h-full bg-emerald-500' : 'h-full bg-amber-500'} style={{ width: `${Math.round(ratio * 100)}%` }} />
                </div>
                {c.missing.length > 0 && (
                  <div className="mt-2 text-xs text-ink-700">
                    <span className="font-medium">Ngày thiếu{missingCount > c.missing.length ? ` (hiển thị ${c.missing.length}/${missingCount})` : ''}: </span>
                    {ranges(c.missing).join(', ')}
                  </div>
                )}
              </div>
            )
          })}
          <Notice tone="info">
            Ngày thiếu của TikTok có thể bù bằng cách nhập tay trên trang <Link to="/finance/tiktok" className="font-medium underline">P&amp;L TikTok</Link> (mục “Bù ngày thiếu”). Ngày nhập tay đang bật được tính là đã phủ. Shopee cần nhập thêm file Order.all cho các ngày còn thiếu.
          </Notice>
        </div>
      )}
    </Card>
  )
}
