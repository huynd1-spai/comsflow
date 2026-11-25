import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { HandoverStatusBadge, OrderCell } from '../../components/wms-ui'
import { CHANNEL_LABEL, downloadText, fmtAge, fmtDateTime, toCsv, type ReconcileData } from '../../components/wms-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'

function Section({ title, count, shown, children, note }: { title: string; count: number; shown: number; children: ReactNode; note?: string }) {
  return (
    <Card title={<span>{title} <Badge tone={count ? 'amber' : 'green'}>{fmtNum(count)}</Badge></span>} padded={false}>
      <div className="p-4">
        {count === 0 ? <Empty>Không có mục nào: đã khớp.</Empty> : children}
        {count > shown && <p className="mt-2 text-xs text-ink-500">Chỉ hiển thị {fmtNum(shown)} / {fmtNum(count)} mục (cũ nhất trước).</p>}
        {note && <p className="mt-2 text-xs text-ink-500">{note}</p>}
      </div>
    </Card>
  )
}

export default function WmsReconcile() {
  const { from, to } = usePeriod()
  const [stale, setStale] = useState(24)
  const q = useQuery({
    queryKey: ['wms', 'reconcile', from, to, stale],
    queryFn: () => get<ReconcileData>('/wms/reconcile', { date_from: from, date_to: to, stale_hours: stale }),
  })
  const d = q.data
  const s = d?.summary

  function exportUnshipped() {
    if (!d) return
    downloadText(`don-chua-xuat-kho_${from}_${to}.csv`, toCsv([
      ['Số đơn', 'Kênh', 'Ngày đơn', 'Khách hàng', 'SL', 'Tuổi đơn (giờ)', 'Đã có vận đơn chưa quét'],
      ...d.unshipped_orders.map((o) => [o.number, CHANNEL_LABEL[o.channel] ?? o.channel, o.date, o.customer, o.qty, o.age_hours, o.has_pending_shipment ? 'Có' : 'Không']),
    ]))
  }

  return (
    <>
      <PageHeader
        title="Đối soát xuất kho"
        subtitle={`Đơn cần giao trong kỳ ${fmtDate(from)} – ${fmtDate(to)} so với vận đơn đã quét xuất kho.`}
        actions={(
          <>
            <label className="flex items-center gap-2 text-sm">Tồn chưa bàn giao quá
              <input type="number" min={1} max={2160} className="!w-20" value={stale} onChange={(e) => setStale(Math.max(1, Math.min(2160, Number(e.target.value) || 24)))} aria-label="Ngưỡng giờ tồn chưa bàn giao" />giờ
            </label>
            <Button variant="secondary" onClick={exportUnshipped} disabled={!d || d.unshipped_orders.length === 0}><Download className="h-4 w-4" />Xuất đơn chưa xuất kho</Button>
          </>
        )}
      />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && s && (
        <div className="space-y-4">
          <section aria-label="Tóm tắt đối soát" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Đơn cần xuất kho" value={fmtNum(s.orders_expected)} sub="Không gồm đơn Nháp / Đã hủy / Hoàn-trả" />
            <Stat label="Tỷ lệ đã quét xuất kho" value={fmtPct(s.ship_rate)} sub={`${fmtNum(s.orders_shipped)} / ${fmtNum(s.orders_expected)} đơn`} tone={s.orders_expected && s.ship_rate < 0.9 ? 'bad' : 'good'} />
            <Stat label="Đơn chưa có vận đơn quét" value={fmtNum(s.orders_unshipped)} sub={`${fmtNum(s.orders_unshipped_over_48h)} đơn quá 48 giờ`} tone={s.orders_unshipped_over_48h ? 'bad' : 'neutral'} />
            <Stat label="Tỷ lệ đã bàn giao" value={fmtPct(s.handover_rate)} sub={`${fmtNum(s.handed_over_in_period)} / ${fmtNum(s.scanned_in_period)} vận đơn đã quét trong kỳ`} />
            <Stat label="Vận đơn quét chưa có đơn" value={fmtNum(s.unmatched_scans)} sub={`${fmtPct(s.unmatched_rate)} số đã quét`} tone={s.unmatched_scans ? 'bad' : 'neutral'} />
            <Stat label={`Tồn chưa bàn giao > ${s.stale_hours} giờ`} value={fmtNum(s.stale_count)} sub="Tính đến hiện tại, không phụ thuộc kỳ" tone={s.stale_count ? 'bad' : 'neutral'} />
            <Stat label="Kiện chênh lệch bàn giao" value={fmtNum(s.discrepancy_parcels)} sub={`${fmtNum(s.handovers_with_discrepancy)} phiếu · ròng ${s.discrepancy_net > 0 ? '+' : ''}${fmtNum(s.discrepancy_net)}`} tone={s.discrepancy_parcels ? 'bad' : 'neutral'} />
            <Stat label="Tỷ lệ quét trùng" value={fmtPct(s.duplicate_rate)} sub={`${fmtNum(s.duplicate_scans)} / ${fmtNum(s.scan_attempts)} lượt quét`} />
          </section>

          <Section title="Đơn chưa có vận đơn quét xuất kho" count={d.unshipped_total} shown={d.unshipped_orders.length}
            note="Khớp theo mã đơn / số đơn đã gắn trên vận đơn, hoặc cột 'Mã vận đơn' của file Shopee Order.all nếu có. Đơn có dấu 'đã có vận đơn nhưng chưa quét' là vận đơn đã tạo/nhập nhưng chưa ai quét.">
            <Table head={[{ label: 'Số đơn' }, { label: 'Kênh' }, { label: 'Ngày đơn' }, { label: 'Khách hàng' }, { label: 'SL', right: true }, { label: 'Tuổi đơn' }, { label: 'Vận đơn' }, { label: '' }]}>
              {d.unshipped_orders.map((o) => (
                <tr key={`${o.channel}:${o.ref}`} className={o.age_hours > 48 ? 'bg-rose-50/50' : ''}>
                  <Td className="whitespace-nowrap font-medium"><Link className="text-brand-700 hover:underline" to={`/orders/list?channel=${o.channel}`} title="Mở danh sách đơn của kênh này">{o.number}</Link></Td>
                  <Td>{CHANNEL_LABEL[o.channel] ?? o.channel}</Td>
                  <Td className="whitespace-nowrap">{fmtDate(o.date)}</Td>
                  <Td className="max-w-[14rem] truncate">{o.customer || '—'}</Td>
                  <Td right>{fmtNum(o.qty)}</Td>
                  <Td className={`whitespace-nowrap ${o.age_hours > 48 ? 'font-medium text-rose-700' : ''}`}>{fmtAge(o.age_hours)}</Td>
                  <Td>{o.has_pending_shipment ? <Badge tone="amber">Đã có vận đơn, chưa quét</Badge> : <span className="text-ink-500">Chưa có</span>}</Td>
                  <Td className="whitespace-nowrap"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?new=1&order=${encodeURIComponent(o.number)}`}>Tạo vận đơn</Link></Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title="Vận đơn đã quét nhưng chưa có đơn hàng" count={d.unmatched_total} shown={d.unmatched_shipments.length}
            note="Vận đơn không có mã đơn và không thấy trong cột mã vận đơn của file Shopee đã nhập. Mở chi tiết để gắn mã đơn.">
            <Table head={[{ label: 'Mã vận đơn' }, { label: 'ĐVVC' }, { label: 'Quét lúc' }, { label: 'Người quét' }, { label: 'Kho' }, { label: 'Đơn hàng' }]}>
              {d.unmatched_shipments.map((x) => (
                <tr key={x.id}>
                  <Td className="whitespace-nowrap font-mono"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(x.tracking_code)}`}>{x.tracking_code}</Link></Td>
                  <Td>{x.carrier_name || '—'}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.scanned_at)}</Td>
                  <Td>{x.scanned_by_name || '—'}</Td>
                  <Td>{x.warehouse_name || '—'}</Td>
                  <Td><OrderCell s={x} /></Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title={`Đã quét nhưng chưa bàn giao quá ${s.stale_hours} giờ`} count={d.stale_total} shown={d.stale_shipments.length}>
            <Table head={[{ label: 'Mã vận đơn' }, { label: 'ĐVVC' }, { label: 'Đơn hàng' }, { label: 'Quét lúc' }, { label: 'Tồn' }, { label: 'Người quét' }]}>
              {d.stale_shipments.map((x) => (
                <tr key={x.id}>
                  <Td className="whitespace-nowrap font-mono"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(x.tracking_code)}`}>{x.tracking_code}</Link></Td>
                  <Td>{x.carrier_name || '—'}</Td>
                  <Td><OrderCell s={x} /></Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.scanned_at)}</Td>
                  <Td className={`whitespace-nowrap ${(x.age_hours ?? 0) > 72 ? 'font-medium text-rose-700' : ''}`}>{fmtAge(x.age_hours)}</Td>
                  <Td>{x.scanned_by_name || '—'}</Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title="Phiếu bàn giao có chênh lệch" count={d.discrepancy_handovers.length} shown={d.discrepancy_handovers.length}
            note="Chênh lệch = số kiện vận chuyển nhận − số kiện đã quét trong phiếu. Hệ thống chưa chỉ ra kiện cụ thể bị thiếu/dư.">
            <Table head={[{ label: 'Phiếu' }, { label: 'ĐVVC' }, { label: 'Xác nhận lúc' }, { label: 'Đã quét', right: true }, { label: 'VC nhận', right: true }, { label: 'Chênh lệch', right: true }, { label: 'Ghi chú' }, { label: 'Trạng thái' }]}>
              {d.discrepancy_handovers.map((h) => (
                <tr key={h.id}>
                  <Td className="whitespace-nowrap font-medium"><Link className="text-brand-700 hover:underline" to={`/wms/handovers?id=${h.id}`}>{h.number}</Link></Td>
                  <Td>{h.carrier_name}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(h.confirmed_at)}</Td>
                  <Td right>{fmtNum(h.expected_count)}</Td>
                  <Td right>{fmtNum(h.carrier_count)}</Td>
                  <Td right className={(h.discrepancy ?? 0) < 0 ? 'font-semibold text-rose-600' : 'font-semibold text-amber-700'}>{(h.discrepancy ?? 0) > 0 ? '+' : ''}{fmtNum(h.discrepancy)}</Td>
                  <Td className="max-w-[16rem] text-xs">{h.confirm_note || '—'}</Td>
                  <Td><HandoverStatusBadge status={h.status} /></Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title="Mã vận đơn bị quét trùng" count={d.duplicate_scans.length} shown={d.duplicate_scans.length}>
            <Table head={[{ label: 'Mã vận đơn' }, { label: 'Số lần trùng', right: true }, { label: 'Lần đầu' }, { label: 'Lần cuối' }]}>
              {d.duplicate_scans.map((x) => (
                <tr key={x.code}>
                  <Td className="font-mono"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(x.code)}`}>{x.code}</Link></Td>
                  <Td right>{fmtNum(x.count)}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.first_at)}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.last_at)}</Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Notice tone="info">
            <ul className="list-disc pl-5">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </Notice>
          <p className="text-xs text-ink-500">Cập nhật lúc {fmtDateTime(d.generated_at)}. Đơn TikTok/Shopee lấy từ file đã nhập (chưa có kết nối API sàn).</p>
        </div>
      )}
    </>
  )
}
