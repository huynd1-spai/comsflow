import { useQuery } from '@tanstack/react-query'
import { Bell } from 'lucide-react'
import { useAuth } from '../../context/AuthContext'
import { get } from '../../lib/api'
import { monthEnd, monthStart } from '../../lib/format'
import { MODULE_NAME, SEVERITY_LABEL, SEVERITY_TONE, type AlertsResponse } from '../bi-model'
import { Badge, ErrorBox, Spinner } from '../ui'
import { usePopover } from './usePopover'

/** This month's open business alerts, for the dashboard and the header bell (one request, shared cache). */
export function useAlerts() {
  const { workspace } = useAuth()
  const allowed = !!workspace?.can.modules?.bi?.read
  const from = monthStart(), to = monthEnd()
  const query = useQuery({
    queryKey: ['bi', 'alerts', 'shell', workspace?.id, from, to], enabled: allowed, staleTime: 5 * 60_000, refetchInterval: 5 * 60_000,
    queryFn: () => get<AlertsResponse>('/bi/alerts', { date_from: from, date_to: to, show: 'active' }),
  })
  return { allowed, query }
}

export function Notifications() {
  const { allowed, query } = useAlerts()
  const { open, setOpen, box } = usePopover()
  const alerts = query.data?.alerts ?? []
  const urgent = alerts.filter((a) => a.severity !== 'info').length
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={urgent ? `Thông báo: ${urgent} việc cần chú ý` : 'Thông báo'}
        className="relative grid h-10 w-10 place-items-center rounded-lg text-ink-700 hover:bg-muted">
        <Bell className="h-5 w-5" strokeWidth={1.75} aria-hidden />
        {urgent > 0 && <span className="absolute right-1 top-1 min-w-4 rounded-full bg-danger px-1 text-center text-[10px] font-bold leading-4 text-white" aria-hidden>{urgent > 99 ? '99+' : urgent}</span>}
      </button>
      {open && (
        <div className="fixed inset-x-3 top-16 z-50 rounded-xl border border-ink-100 bg-white shadow-xl sm:absolute sm:inset-x-auto sm:right-0 sm:top-12 sm:w-96">
          <div className="border-b border-ink-100 px-4 py-3"><b className="text-sm text-ink-900">Thông báo</b><span className="ml-2 text-xs text-ink-500">Cảnh báo tháng này</span></div>
          <div className="scroll-thin max-h-[60vh] overflow-y-auto">
            {!allowed && <p className="px-4 py-6 text-center text-sm text-ink-500">Vai trò của bạn chưa được xem cảnh báo quản trị.</p>}
            {allowed && query.isLoading && <div className="px-4 py-3"><Spinner variant="lines" /></div>}
            {allowed && <div className="empty:hidden p-3"><ErrorBox error={query.error} /></div>}
            {allowed && query.data && !alerts.length && <p className="px-4 py-6 text-center text-sm text-ink-500">Không có cảnh báo nào đang mở.</p>}
            <ul className="divide-y divide-ink-100">
              {alerts.slice(0, 6).map((a) => (
                <li key={`${a.module}-${a.code}-${a.fingerprint}`}>
                  <a href={a.link ?? '/bi/alerts'} target="_blank" rel="noopener" onClick={() => setOpen(false)} className="block px-4 py-3 hover:bg-subtle">
                    <span className="flex items-center gap-2"><Badge tone={SEVERITY_TONE[a.severity]}>{SEVERITY_LABEL[a.severity]}</Badge><span className="text-xs text-ink-500">{MODULE_NAME[a.module] ?? a.module}</span></span>
                    <span className="mt-1 line-clamp-2 block text-[13px] text-ink-800">{a.message}</span>
                  </a>
                </li>
              ))}
            </ul>
          </div>
          {allowed && <a href="/bi/alerts" target="_blank" rel="noopener" onClick={() => setOpen(false)} className="block rounded-b-xl border-t border-ink-100 px-4 py-3 text-center text-[13px] font-semibold text-brand-700 hover:bg-subtle">Xem tất cả cảnh báo</a>}
        </div>
      )}
    </div>
  )
}
