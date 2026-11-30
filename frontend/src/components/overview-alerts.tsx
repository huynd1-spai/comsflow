import { ArrowUpRight, PackageSearch } from 'lucide-react'
import { session } from '../lib/api'
import { useAuth } from '../context/AuthContext'
import { MODULE_NAME, SEVERITY_LABEL, SEVERITY_TONE } from './bi-model'
import type { UnmappedCode } from './orders-model'
import { useAlerts } from './shell/Notifications'
import { Badge, Card, Empty, ErrorBox, Spinner } from './ui'

const RANK = { danger: 0, warning: 1, info: 2 } as const

/** "What needs attention now": business alerts, most severe first, plus data gaps that block correct numbers. */
export function AlertPanel({ unmapped = [] }: { unmapped?: UnmappedCode[] }) {
  const { workspace } = useAuth()
  const { allowed, query } = useAlerts()
  const alerts = [...(query.data?.alerts ?? [])].sort((a, b) => RANK[a.severity] - RANK[b.severity]).slice(0, 6)
  const open = () => { session.workspace = workspace?.id ?? null }
  const row = 'flex items-start gap-3 px-4 py-3 hover:bg-subtle sm:px-5'
  const nothing = !unmapped.length && (!allowed || (query.data && !alerts.length))

  return (
    <Card title="Cần xử lý ngay" description={allowed ? 'Cảnh báo tháng này, mức nặng xếp trước.' : 'Vấn đề dữ liệu trong kỳ đang xem.'} padded={false}
      actions={allowed ? <a href="/bi/alerts" target="_blank" rel="noopener" onClick={open} className="inline-flex min-h-8 items-center gap-1 text-[13px] font-semibold text-brand-700 hover:underline">Tất cả cảnh báo <ArrowUpRight className="h-4 w-4" aria-hidden /></a> : undefined}>
      {allowed && (query.isLoading || query.error) && <div className="p-5">{query.isLoading && <Spinner variant="lines" />}<ErrorBox error={query.error} /></div>}
      {nothing && <div className="p-5"><Empty>Không có vấn đề nào cần xử lý ngay.</Empty></div>}
      <ul className="divide-y divide-ink-100">
        {unmapped.length > 0 && (
          <li>
            <a href="/orders" target="_blank" rel="noopener" onClick={open} className={row}>
              <Badge tone="amber">Dữ liệu</Badge>
              <span className="min-w-0 flex-1 text-sm text-ink-800">{unmapped.length} mã sản phẩm trong đơn sàn chưa có trong Master Data.<span className="mt-0.5 flex items-center gap-1 text-xs text-ink-500"><PackageSearch className="h-3.5 w-3.5" aria-hidden />Đơn hàng · khai báo để tính đúng giá vốn</span></span>
              <ArrowUpRight className="h-4 w-4 shrink-0 text-ink-300" aria-hidden />
            </a>
          </li>
        )}
        {alerts.map((a) => (
          <li key={`${a.module}-${a.code}-${a.fingerprint}`}>
            <a href={a.link ?? '/bi/alerts'} target="_blank" rel="noopener" onClick={open} className={row}>
              <Badge tone={SEVERITY_TONE[a.severity]}>{SEVERITY_LABEL[a.severity]}</Badge>
              <span className="min-w-0 flex-1 text-sm text-ink-800">{a.message}<span className="mt-0.5 block text-xs text-ink-500">{MODULE_NAME[a.module] ?? a.module}</span></span>
              <ArrowUpRight className="h-4 w-4 shrink-0 text-ink-300" aria-hidden />
            </a>
          </li>
        ))}
      </ul>
    </Card>
  )
}
