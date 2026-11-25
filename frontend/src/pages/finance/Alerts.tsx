import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Badge, Card, ChannelBadge, Empty, ErrorBox, PageHeader, Spinner } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate } from '../../lib/format'
import type { Alert } from '../../lib/types'

const SEVERITIES: { id: Alert['severity']; label: string; tone: 'red' | 'amber' | 'blue'; box: string }[] = [
  { id: 'danger', label: 'Nghiêm trọng', tone: 'red', box: 'border-rose-200 bg-rose-50' },
  { id: 'warning', label: 'Cảnh báo', tone: 'amber', box: 'border-amber-200 bg-amber-50' },
  { id: 'info', label: 'Thông tin', tone: 'blue', box: 'border-sky-200 bg-sky-50' },
]

const CODE_LABEL: Record<string, string> = {
  'data-quality': 'Chất lượng dữ liệu', 'negative-profit': 'Kênh đang lỗ', 'expense-unmatched': 'Chi phí chưa phân bổ được',
  'stale-drafts': 'Đơn nháp tồn đọng', 'budget-overrun': 'Vượt ngân sách',
}

/** Where the user can fix the problem behind an alert. */
function target(a: Alert): { to: string; label: string } {
  if (a.code === 'expense-unmatched') return { to: '/finance/expenses', label: 'Mở Chi phí' }
  if (a.code === 'stale-drafts') return { to: '/finance/retail', label: 'Mở Bán lẻ' }
  if (a.code === 'budget-overrun') return { to: '/finance/cashbook', label: 'Mở Ngân sách' }
  if (a.channel === 'tiktok') return { to: '/finance/tiktok', label: 'Mở P&L TikTok' }
  if (a.channel === 'shopee') return { to: '/finance/shopee', label: 'Mở P&L Shopee' }
  if (a.channel === 'retail') return { to: '/finance/retail', label: 'Mở Bán lẻ' }
  return { to: '/finance', label: 'Mở Tổng quan' }
}

export default function Alerts() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['alerts', from, to], queryFn: () => get<Alert[]>('/alerts', { date_from: from, date_to: to }) })
  const list = q.data ?? []
  return (
    <>
      <PageHeader title="Cảnh báo" subtitle={`Các vấn đề dữ liệu và kết quả cần xem trong kỳ ${fmtDate(from)} → ${fmtDate(to)}.`} />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data && list.length === 0 && <Empty>Không có cảnh báo</Empty>}
      {q.data && list.length > 0 && (
        <div className="space-y-5">
          {SEVERITIES.map((s) => {
            const items = list.filter((a) => a.severity === s.id)
            if (items.length === 0) return null
            return (
              <Card key={s.id} title={<span className="flex items-center gap-2">{s.label} <Badge tone={s.tone}>{items.length}</Badge></span>} padded={false}>
                <ul className="divide-y divide-ink-100">
                  {items.map((a, i) => {
                    const t = target(a)
                    return (
                      <li key={`${a.code}-${i}`} className="flex flex-wrap items-start gap-x-3 gap-y-1 p-4 text-sm">
                        <div className={`flex min-w-0 flex-1 flex-col gap-1 rounded-lg border p-3 ${s.box}`}>
                          <div className="flex flex-wrap items-center gap-2"><ChannelBadge channel={a.channel} /><span className="text-xs font-medium text-ink-500">{CODE_LABEL[a.code] ?? a.code}</span></div>
                          <div className="break-words text-ink-900">{a.message}</div>
                        </div>
                        <Link to={t.to} className="self-center whitespace-nowrap text-sm font-medium text-brand-600 underline">{t.label}</Link>
                      </li>
                    )
                  })}
                </ul>
              </Card>
            )
          })}
        </div>
      )}
    </>
  )
}
