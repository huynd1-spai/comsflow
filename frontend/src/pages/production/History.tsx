import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { OrderStatusBadge } from '../../components/production-parts'
import { EVENT_LABEL, ORDER_STATUS_LABEL, fmtDateTime, fmtDec, type DeliveryStats, type History, type OrderStatus } from '../../components/production-model'
import { Badge, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct, fmtVnd } from '../../lib/format'

function rateTone(v: number | null, good = 0.9, ok = 0.7): 'good' | 'bad' | 'neutral' { return v == null ? 'neutral' : v >= good ? 'good' : v < ok ? 'bad' : 'neutral' }

function describe(t: History['timeline'][number]): string {
  const d = t.data as Record<string, unknown>
  const st = (v: unknown) => ORDER_STATUS_LABEL[v as OrderStatus] ?? String(v)
  if (t.type === 'receipt') return `${d.order ? `Lệnh ${d.order} · ` : ''}nhận ${fmtNum(Number(d.received))}, lỗi ${fmtNum(Number(d.rejected))}`
  if (t.action === 'status' || t.action === 'receipt' || t.action === 'receipt_void') return [d.from ? `${st(d.from)} → ${st(d.to)}` : '', d.reason ? `lý do: ${d.reason}` : ''].filter(Boolean).join(' · ')
  if (t.action === 'amend') return 'Đổi hạn giao / ghi chú' + (d.reason ? ` · ${d.reason}` : '')
  return ''
}

export default function ProductionHistory() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['production', 'history', from, to], queryFn: () => get<History>('/production/history', { date_from: from, date_to: to }) })
  const h = q.data
  const rate = (s: DeliveryStats) => fmtPct(s.on_time_rate, 0)
  return (
    <>
      <PageHeader title="Lịch sử & giao nhận" subtitle={`Hiệu quả giao hàng của nhà cung cấp trong kỳ ${fmtDate(from)} – ${fmtDate(to)} (đổi kỳ ở thanh trên cùng).`} />
      <div className="space-y-4">
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {h && (
          <>
            <Notice tone="info">{h.note} Chỉ tính lệnh có ngày hoàn tất (nhận đủ hoặc đóng) trong kỳ; lệnh quá hạn luôn tính theo hôm nay.</Notice>
            <section aria-label="Chỉ số giao nhận" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Giao đúng hạn" value={rate(h.overall)} tone={rateTone(h.overall.on_time_rate)} sub={`${h.overall.on_time}/${h.overall.orders_completed} lệnh hoàn tất`} />
              <Stat label="Trễ trung bình" value={h.overall.avg_delay_days == null ? '—' : `${fmtDec(h.overall.avg_delay_days)} ngày`} sub="Tính trên mọi lệnh hoàn tất (đúng hạn = 0)" />
              <Stat label="Tỷ lệ đáp ứng" value={fmtPct(h.overall.fill_rate, 0)} tone={rateTone(h.overall.fill_rate, 0.95, 0.85)} sub="Hàng nhận ÷ hàng đặt" />
              <Stat label="Lệnh quá hạn" value={h.overall.overdue_open} tone={h.overall.overdue_open ? 'bad' : 'neutral'} sub="Đang mở, đã quá hạn giao" />
            </section>

            <Card title="Lệnh đang mở và quá hạn giao" padded={false}>
              {h.overdue.length === 0 ? <div className="p-4"><Empty>Không có lệnh nào quá hạn.</Empty></div> : (
                <Table head={[{ label: 'Lệnh' }, { label: 'Nhà cung cấp' }, { label: 'Hạn giao' }, { label: 'Trễ', right: true }, { label: 'Còn thiếu', right: true }, { label: 'Giá trị còn thiếu', right: true }, { label: 'Trạng thái' }]}>
                  {h.overdue.map((o) => <tr key={o.id}><Td><Link to="/production/orders" className="font-medium text-brand-700 hover:underline">{o.number}</Link></Td><Td>{o.supplier_name ?? '—'}</Td><Td>{fmtDate(o.due_date)}</Td>
                    <Td right className="text-rose-600">{o.days_overdue} ngày</Td><Td right>{fmtNum(o.qty_remaining)}</Td><Td right>{fmtVnd(o.value_remaining)}</Td><Td><OrderStatusBadge status={o.status} /></Td></tr>)}
                </Table>
              )}
            </Card>

            <Card title="Bảng điểm nhà cung cấp" padded={false}>
              {h.suppliers.length === 0 ? <div className="p-4"><Empty>Chưa có lệnh nào hoàn tất hoặc đang mở trong kỳ.</Empty></div> : (
                <Table head={[{ label: 'Nhà cung cấp' }, { label: 'Hoàn tất', right: true }, { label: 'Đúng hạn', right: true }, { label: 'Trễ TB (ngày)', right: true }, { label: 'Đáp ứng', right: true }, { label: 'Đang mở', right: true }, { label: 'Quá hạn', right: true }]}>
                  {h.suppliers.map((s) => <tr key={s.supplier_id ?? 'none'}><Td className="font-medium">{s.supplier_name}</Td><Td right>{s.orders_completed}</Td>
                    <Td right className={s.on_time_rate != null && s.on_time_rate < 0.7 ? 'text-rose-600' : ''}>{rate(s)}</Td><Td right>{s.avg_delay_days == null ? '—' : fmtDec(s.avg_delay_days)}</Td>
                    <Td right>{fmtPct(s.fill_rate, 0)}</Td><Td right>{s.orders_open}</Td><Td right>{s.overdue_open ? <Badge tone="red">{s.overdue_open}</Badge> : 0}</Td></tr>)}
                </Table>
              )}
            </Card>

            <Card title="Dòng thời gian lệnh & phiếu nhập" padded={false}>
              {h.timeline.length === 0 ? <div className="p-4"><Empty>Không có hoạt động nào trong kỳ.</Empty></div> : (
                <Table head={[{ label: 'Thời điểm' }, { label: 'Loại' }, { label: 'Số' }, { label: 'Nhà cung cấp' }, { label: 'Chi tiết' }]}>
                  {h.timeline.map((t, i) => <tr key={`${t.ref_id}-${i}`}><Td className="whitespace-nowrap">{fmtDateTime(t.at)}</Td>
                    <Td>{t.type === 'receipt' ? <Badge tone={t.action === 'receipt' ? 'green' : 'red'}>{t.action === 'receipt' ? 'Phiếu nhập' : 'Hủy phiếu nhập'}</Badge> : <Badge tone="blue">{EVENT_LABEL[t.action] ?? t.action}</Badge>}</Td>
                    <Td className="font-medium">{t.number}</Td><Td>{t.supplier_name ?? '—'}</Td><Td className="text-ink-500">{describe(t)}</Td></tr>)}
                </Table>
              )}
            </Card>
          </>
        )}
      </div>
    </>
  )
}
