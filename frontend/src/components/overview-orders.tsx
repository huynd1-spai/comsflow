import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, ArrowRight, Banknote, CheckCircle2, Clock, ListOrdered, Undo2 } from 'lucide-react'
import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'
import { useAuth } from '../context/AuthContext'
import { usePeriod } from '../context/PeriodContext'
import { get, session } from '../lib/api'
import { MUTED, STATUS } from '../lib/chart'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { OrderDetailModal } from './orders-detail'
import { CHANNEL_NAME, ORDER_CHANNELS, type OrderChannel, type OrdersPage, type OrdersSummary, type UnifiedOrder } from './orders-model'
import { OrderChannelBadge, OrderStatusBadge } from './orders-parts'
import { COUNTED_STATUSES, WORK_GROUPS, daysAgo, orderListUrl, type WorkGroup } from './overview-model'
import { AlertPanel } from './overview-alerts'
import { useAlerts } from './shell/Notifications'
import { buttonClass, Card, Empty, ErrorBox, PageHeader, Spinner, Stat, Table, Td, Copyable } from './ui'

const SERIES_OF: Record<WorkGroup, string> = { done: STATUS.good, pending: STATUS.warning, closed: MUTED }
const GROUPS = Object.keys(WORK_GROUPS) as WorkGroup[]

/**
 * Overview of the day's work. All order numbers come from /orders/summary, which counts the same rows the order list
 * returns for the same period, channel and status, so a card and the list it opens always agree.
 */
export function OrdersOverviewDashboard({ greeting }: { greeting: string }) {
  const { from, to } = usePeriod()
  const { workspace } = useAuth()
  const [channel, setChannel] = useState<OrderChannel | ''>('')
  const [detail, setDetail] = useState<UnifiedOrder | null>(null)
  const alerts = useAlerts()

  const summary = useQuery({ queryKey: ['orders', 'summary', from, to], queryFn: () => get<OrdersSummary>('/orders/summary', { date_from: from, date_to: to }) })
  const waiting = useQuery({
    queryKey: ['orders', 'list', 'waiting', from, to, channel],
    queryFn: () => get<OrdersPage>('/orders', { date_from: from, date_to: to, channel: channel || undefined, status: WORK_GROUPS.pending.statuses, limit: 500 }),
  })

  const s = summary.data
  const daily = (s?.daily ?? []).filter((d) => !channel || d.channel === channel)
  const sum = (g: WorkGroup) => daily.reduce((n, d) => n + d[g], 0)
  const done = sum('done'), pending = sum('pending'), closed = sum('closed')
  const total = done + pending + closed
  const revenue = daily.reduce((n, d) => n + d.revenue, 0)
  const days = [...new Set(daily.map((d) => d.date))].sort().map((date) => {
    const rows = daily.filter((d) => d.date === date)
    return { date, done: rows.reduce((n, d) => n + d.done, 0), pending: rows.reduce((n, d) => n + d.pending, 0), closed: rows.reduce((n, d) => n + d.closed, 0) }
  })
  const byChannel = ORDER_CHANNELS.filter((c) => !channel || c === channel).map((c) => {
    const rows = (s?.daily ?? []).filter((d) => d.channel === c)
    return { channel: c, pending: rows.reduce((n, d) => n + d.pending, 0), total: rows.reduce((n, d) => n + d.done + d.pending + d.closed, 0) }
  }).sort((a, b) => b.pending - a.pending || b.total - a.total)
  const maxPending = Math.max(1, ...byChannel.map((c) => c.pending))
  const oldest = [...(waiting.data?.items ?? [])].sort((a, b) => a.date.localeCompare(b.date)).slice(0, 6)

  const open = () => { session.workspace = workspace?.id ?? null }
  const link = (filters: { status?: string; channel?: string } = {}) => orderListUrl(from, to, { channel: channel || undefined, ...filters })
  const openDay = (date: string, group: WorkGroup) => { open(); window.open(orderListUrl(date, date, { channel: channel || undefined, status: WORK_GROUPS[group].statuses }), '_blank', 'noopener') }
  const scope = `Kỳ ${fmtDate(from)} – ${fmtDate(to)}, ${channel ? CHANNEL_NAME[channel] : 'mọi kênh'}.`
  const urgent = (alerts.query.data?.counts.danger ?? 0) + (alerts.query.data?.counts.warning ?? 0)

  return (
    <>
      <PageHeader title="Dashboard tổng quan" subtitle={`${greeting} Đơn hàng đa kênh và những việc cần xử lý. Bấm một chỉ số hoặc một nhóm để mở đúng danh sách.`}
        actions={<a href={link()} target="_blank" rel="noopener" onClick={open} className={buttonClass('primary')}><ListOrdered className="h-4 w-4" aria-hidden />Mở danh sách đơn</a>}
        filters={(
          <label className="flex items-center gap-2 text-[13px] font-semibold text-ink-700">Phạm vi
            <select className="!w-auto" value={channel} onChange={(e) => setChannel(e.target.value as OrderChannel | '')} aria-label="Phạm vi kênh bán">
              <option value="">Mọi kênh</option>
              {ORDER_CHANNELS.map((c) => <option key={c} value={c}>{CHANNEL_NAME[c]}</option>)}
            </select>
          </label>
        )} />

      {summary.isLoading && <Spinner variant="cards" />}
      <ErrorBox error={summary.error} />

      {s && (
        <div className="space-y-6">
          <section aria-label="Chỉ số chính" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            <Stat label="Đơn cần quản lý" value={fmtNum(total)} unit="đơn" icon={ListOrdered} sub={scope} href={link()} onClick={open}
              info="Số đơn có ngày nằm trong kỳ, gồm mọi trạng thái. Đơn TikTok và Shopee lấy từ file đã nhập." />
            <Stat label={WORK_GROUPS.done.label} value={fmtNum(done)} unit="đơn" icon={CheckCircle2} sub={total ? `${Math.round((done / total) * 100)}% số đơn` : 'Chưa có đơn'} href={link({ status: WORK_GROUPS.done.statuses })} onClick={open}
              info="Đơn ở trạng thái Hoàn thành. Với TikTok là đơn có doanh thu trong file quyết toán." />
            <Stat label={WORK_GROUPS.pending.label} value={fmtNum(pending)} unit="đơn" icon={Clock} sub="Nháp, đã xác nhận hoặc đang xử lý" href={link({ status: WORK_GROUPS.pending.statuses })} onClick={open}
              info="Đơn chưa hoàn thành, chưa hủy và chưa hoàn trả." />
            <Stat label={WORK_GROUPS.closed.label} value={fmtNum(closed)} unit="đơn" icon={Undo2} sub={total ? `${Math.round((closed / total) * 100)}% số đơn` : 'Chưa có đơn'} href={link({ status: WORK_GROUPS.closed.statuses })} onClick={open}
              info="Đơn đã hủy hoặc được ghi nhận hoàn trả. Không tính vào doanh thu." />
            <Stat label="Doanh thu" value={fmtNum(Math.round(revenue))} unit="₫" icon={Banknote} sub="Không gồm Nháp, Đã hủy, Hoàn/trả" href={link({ status: COUNTED_STATUSES })} onClick={open}
              info="Tổng doanh thu của đơn Hoàn thành, Đã xác nhận và Đang xử lý. Đây là số tạm tính, chưa phải tiền đã về." />
            {alerts.allowed && (
              <Stat label="Cảnh báo cần xử lý" value={alerts.query.data ? fmtNum(urgent) : '—'} unit="việc" icon={AlertTriangle} tone={urgent ? 'bad' : undefined}
                sub="Tháng này, mức nghiêm trọng và cảnh báo" href="/bi/alerts" onClick={open}
                info="Cảnh báo đang mở của tất cả phân hệ trong tháng hiện tại. Chỉ số này không theo bộ lọc kỳ và kênh ở trên." />
            )}
          </section>

          <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card title="Xu hướng đơn theo ngày" description={`Đơn vị: đơn. ${scope} Bấm một cột để mở các đơn của ngày đó.`}>
              {!days.length ? <Empty>Không có đơn trong phạm vi này.</Empty> : (
                <>
                  <div className="h-72" role="img" aria-label={`Biểu đồ cột chồng số đơn theo ngày. ${WORK_GROUPS.done.label} ${done}, ${WORK_GROUPS.pending.label} ${pending}, ${WORK_GROUPS.closed.label} ${closed}.`}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={days} maxBarSize={36}>
                        <CartesianGrid vertical={false} /><XAxis dataKey="date" tickFormatter={(v: string) => `${v.slice(8)}/${v.slice(5, 7)}`} interval="preserveStartEnd" minTickGap={16} /><YAxis allowDecimals={false} width={36} />
                        <ChartTooltip labelFormatter={(v) => fmtDate(String(v))} formatter={(v) => `${fmtNum(Number(v))} đơn`} /><Legend />
                        {GROUPS.map((g) => <Bar key={g} dataKey={g} name={WORK_GROUPS[g].label} stackId="day" fill={SERIES_OF[g]} stroke="#fff" strokeWidth={1} cursor="pointer" onClick={(d) => openDay(String((d as unknown as { payload: { date: string } }).payload.date), g)} />)}
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  <details className="mt-3">
                    <summary className="min-h-8 cursor-pointer text-[13px] font-semibold text-brand-700">Xem dạng bảng</summary>
                    <div className="mt-2 overflow-hidden rounded-lg border border-ink-100">
                      <Table head={[{ label: 'Ngày' }, ...GROUPS.map((g) => ({ label: WORK_GROUPS[g].label, right: true }))]}>
                        {days.map((d) => (
                          <tr key={d.date}>
                            <Td>{fmtDate(d.date)}</Td>
                            {GROUPS.map((g) => <Td key={g} right>{d[g] ? <a className="inline-block min-w-8 font-semibold text-brand-700 hover:underline" href={orderListUrl(d.date, d.date, { channel: channel || undefined, status: WORK_GROUPS[g].statuses })} target="_blank" rel="noopener" onClick={open}>{fmtNum(d[g])}</a> : 0}</Td>)}
                          </tr>
                        ))}
                      </Table>
                    </div>
                  </details>
                </>
              )}
            </Card>

            <Card title="Tồn đọng theo kênh" description="Số đơn đang chờ, xếp từ nhiều đến ít.">
              <ul className="space-y-1">
                {byChannel.map((c) => (
                  <li key={c.channel}>
                    <a href={orderListUrl(from, to, { channel: c.channel, status: WORK_GROUPS.pending.statuses })} target="_blank" rel="noopener" onClick={open}
                      className="block rounded-lg px-2 py-2 hover:bg-subtle" aria-label={`${CHANNEL_NAME[c.channel]}: ${c.pending} đơn đang chờ trên ${c.total} đơn. Mở danh sách.`}>
                      <span className="flex items-baseline justify-between gap-3 text-sm"><b className="truncate font-semibold text-ink-900">{CHANNEL_NAME[c.channel]}</b><span className="num shrink-0 text-ink-500"><b className="text-ink-900">{fmtNum(c.pending)}</b> chờ / {fmtNum(c.total)} đơn</span></span>
                      <span className="mt-1.5 block h-2 rounded-full bg-muted"><span className="block h-full rounded-full bg-brand-500" style={{ width: `${(c.pending / maxPending) * 100}%` }} /></span>
                    </a>
                  </li>
                ))}
              </ul>
              {!pending && <p className="mt-3 text-[13px] text-ink-500">Không kênh nào còn đơn chờ trong phạm vi này.</p>}
            </Card>
          </div>

          <div className="grid gap-6 2xl:grid-cols-2">
            <AlertPanel unmapped={s.unmapped_codes} />
            <Card title="Đơn chờ lâu nhất" description="Ưu tiên đơn có ngày cũ nhất. Bấm số đơn để xem chi tiết." padded={false}
              actions={pending > oldest.length ? <a href={link({ status: WORK_GROUPS.pending.statuses })} target="_blank" rel="noopener" onClick={open} className="inline-flex min-h-8 items-center gap-1 text-[13px] font-semibold text-brand-700 hover:underline">Xem cả {fmtNum(pending)} đơn <ArrowRight className="h-4 w-4" aria-hidden /></a> : undefined}>
              {(waiting.isLoading || waiting.error) ? <div className="p-5">{waiting.isLoading && <Spinner />}<ErrorBox error={waiting.error} /></div>
                : !oldest.length ? <div className="p-5"><Empty>Không có đơn nào đang chờ trong phạm vi này.</Empty></div> : (
                  <Table head={[{ label: 'Số đơn' }, { label: 'Kênh' }, { label: 'Lý do cần chú ý' }, { label: 'Trạng thái' }]}>
                    {oldest.map((o) => (
                      <tr key={`${o.channel}:${o.ref}`}>
                        <Td><Copyable value={o.number} label="số đơn"><button type="button" onClick={() => setDetail(o)} className="whitespace-nowrap font-semibold text-brand-700 hover:underline">{o.number}</button></Copyable></Td>
                        <Td><OrderChannelBadge channel={o.channel} /></Td>
                        <Td className="whitespace-nowrap text-ink-700">{daysAgo(o.date) ? `Chờ ${fmtNum(daysAgo(o.date))} ngày` : 'Mới trong hôm nay'} <span className="text-ink-500">· từ {fmtDate(o.date)} · {fmtVnd(o.revenue)}</span></Td>
                        <Td><OrderStatusBadge status={o.status} label={o.status_label} /></Td>
                      </tr>
                    ))}
                  </Table>
                )}
            </Card>
          </div>
        </div>
      )}
      {detail && <OrderDetailModal order={detail} onClose={() => setDetail(null)} />}
    </>
  )
}
