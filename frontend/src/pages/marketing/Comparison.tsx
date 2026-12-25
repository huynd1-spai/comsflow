import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { GMV_MODES, batchLabel, downloadFile, numOr, ratioX, vndOr, type CompareGroup, type Comparison as Data } from '../../components/marketing-ref-model'
import { Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'
import { useKept } from '../../lib/kept'

const METRICS: [string, (g: CompareGroup) => string][] = [
  ['KOC có dữ liệu', (g) => numOr(g.creators_with_data, '—')], ['KOC có GMV', (g) => numOr(g.creators_with_gmv, '—')], ['GMV Affiliate', (g) => vndOr(g.gmv)], ['GMV LIVE', (g) => vndOr(g.live_gmv)],
  ['GMV Video', (g) => vndOr(g.video_gmv)], ['GMV thẻ sản phẩm', (g) => vndOr(g.card_gmv)], ['Đơn Affiliate', (g) => numOr(g.orders, '—')], ['Số món bán', (g) => numOr(g.units, '—')],
  ['Đơn mẫu', (g) => fmtNum(g.sample_count)], ['Sản phẩm mẫu', (g) => fmtNum(g.sample_qty)], ['Giá vốn mẫu', (g) => vndOr(g.sample_cost)], ['Phí ship', (g) => vndOr(g.ship_cost)], ['Đóng gói và khác', (g) => vndOr(g.extra_cost)],
  ['Booking fee', (g) => vndOr(g.booking_fees)], ['Phí Agency', (g) => vndOr(g.agency_fees)], ['Chi phí ghi nhận', (g) => vndOr(g.cost)], ['Đã trả (thanh toán)', (g) => vndOr(g.paid)],
  ['GMV / chi phí', (g) => ratioX(g.gmv_per_cost)], ['Chi phí trên 1.000 ₫ GMV', (g) => vndOr(g.cost_per_1000_gmv, '—')],
]

export default function Comparison() {
  const [batch, setBatch] = useKept('Comparison.batch', '')
  const [mode, setMode] = useKept('Comparison.mode', 'historical')
  const [error, setError] = useState<unknown>(null)
  const q = useQuery({ queryKey: ['marketing', 'comparison', batch, mode], queryFn: () => get<Data>('/marketing/affiliate/comparison', { batch_id: batch, mode }) })
  const d = q.data
  return (
    <>
      <PageHeader title="Shop và Agency" subtitle="So hai nguồn booking trên cùng một kỳ báo cáo; chi phí ghi nhận của cùng kỳ."
        actions={<Button variant="secondary" onClick={() => { setError(null); downloadFile('/marketing/affiliate/comparison/export', { batch_id: batch, mode }, 'shop-vs-agency.xlsx').catch(setError) }}><Download className="h-4 w-4" />Xuất Excel</Button>} />
      <div className="space-y-6">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="field block"><span>Báo cáo</span><select value={batch} onChange={(e) => setBatch(e.target.value)}><option value="">Kỳ mới nhất</option>{(d?.batches ?? []).map((b) => <option key={b.id} value={b.id}>{batchLabel(b)}</option>)}</select></label>
          <label className="field block"><span>Cơ sở phân loại</span><select value={mode} onChange={(e) => setMode(e.target.value)}>{GMV_MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}</select></label>
        </div>
        <ErrorBox error={q.error ?? error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && (
          <>
            {!d.batch && <Empty>Chưa có báo cáo Creator List: phần GMV để trống, chi phí tính toàn thời gian. <Link to="/marketing/datacenter" className="text-brand-700 underline">Nhập báo cáo</Link></Empty>}
            {d.overlaps.length > 0 && <Notice tone="warning">Có báo cáo khác của gian hàng này chồng lấn kỳ: {d.overlaps.map(batchLabel).join('; ')}. Chỉ báo cáo đang chọn được tính.</Notice>}
            <Card title={d.batch ? batchLabel(d.batch) : 'Chi phí theo nguồn'} padded={false}>
              <Table head={[{ label: 'Chỉ số' }, ...d.groups.map((g) => ({ label: g.label, right: true }))]}>
                {METRICS.map(([label, fn]) => <tr key={label}><Td className="font-medium">{label}</Td>{d.groups.map((g) => <Td key={g.group} right>{fn(g)}</Td>)}</tr>)}
              </Table>
            </Card>
            <Notice tone="info">Đây là GMV của <strong>nhóm KOC</strong>, không phải GMV chắc chắn do từng booking tạo ra. KOC có hai loại booking trong kỳ hoặc không xác định được nằm ở "Chưa phân bổ". Bốn nhóm cộng lại bằng tổng báo cáo.<ul className="mt-1">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice>
          </>
        )}
      </div>
    </>
  )
}
