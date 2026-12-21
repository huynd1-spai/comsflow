// "00 Báo cáo tổng quan": the module's landing page. Every figure opens its source rows and exports them with the same
// filters. Sample progress is shown apart from production-order progress.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlertTriangle, ChevronDown, Download } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { OrderDetailModal } from '../../components/production-order-detail'
import { saveFile } from '../../components/production-parts'
import { SAMPLE_STATUSES, SAMPLE_TONE, type DashboardData, type DrillRow, type Metric } from '../../components/production-quality-model'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td, Stat } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtStamp } from '../../lib/format'
import { useKept } from '../../lib/kept'

const GROUPS: [string, string[]][] = [
  ['Sản lượng', ['ordered', 'received_new', 'accepted', 'pending_delivery', 'quality_short', 'pending_qc', 'rework_open', 'rejected']],
  ['Hàng chờ kiểm / chờ sửa theo nơi hàng đang nằm', ['pending_first_qc', 'awaiting_reqc', 'at_workshop', 'rework_unsent']],
  ['Đúng tiến độ giao (OTD theo lịch gốc; lịch mới nhất chỉ để tham khảo)', ['otd_qty', 'otd_batch', 'otd_latest_qty', 'otd_latest_batch', 'no_schedule']],
  ['Chất lượng & hàng lỗi', ['fpy', 'acc_over_received', 'defect_rate', 'defect_observations', 'open_defects', 'handling_days']],
  ['Đối soát thêm', ['ordered_original', 'released', 'excess', 'accepted_excess', 'qc_blocked', 'legacy_unassessed', 'shortage_unassessed']],
]
const BAD = ['quality_short', 'rework_open', 'rejected', 'open_defects', 'at_workshop', 'rework_unsent']
const EMPTY = { basis: 'order', date_from: '', date_to: '', supplier: '', sku: '', color: '', size: '', status: '', order: '' }

export const metricValue = (m: Metric): string => {
  if (m.value === null) return '—'
  if (m.unit === '%') return `${String(Number(m.value.toFixed(1))).replace('.', ',')}%`
  return m.unit === 'ngày' ? String(Number(m.value.toFixed(1))).replace('.', ',') : fmtNum(m.value)
}

export default function ProductionDashboard() {
  const [f, setF] = useKept('ProductionDashboard.f', EMPTY)
  const [open, setOpen] = useState<string | null>(null)
  const [more, setMore] = useKept('ProductionDashboard.more', false)
  const q = useQuery({ queryKey: ['production', 'dashboard', f], queryFn: () => get<DashboardData>('/production/dashboard', f), placeholderData: keepPreviousData })
  const d = q.data
  const byKey = new Map(d?.metrics.map((m) => [m.key, m]))
  const hidden = (['sku', 'color', 'size', 'status', 'order'] as const).filter((k) => f[k])
  const set = (k: keyof typeof EMPTY, v: string) => setF((x) => ({ ...x, [k]: v }))

  return (
    <>
      <PageHeader title="Tổng quan sản xuất" subtitle="Từ mẫu được duyệt đến hàng đạt: đặt, nhận, QC, hàng lỗi và đúng hạn. Bấm một chỉ số để xem dữ liệu nguồn." />
      <div className="space-y-6">
        <Card>
          <div className="filter-grid">
            <Field label="Trục ngày" hint="Ba trục không trộn nhau."><select value={f.basis} onChange={(e) => set('basis', e.target.value)}><option value="order">Ngày lập lệnh</option><option value="receipt">Ngày nhận hàng</option><option value="qc">Ngày duyệt QC</option></select></Field>
            <Field label="Từ ngày"><input type="date" value={f.date_from} onChange={(e) => set('date_from', e.target.value)} /></Field>
            <Field label="Đến ngày"><input type="date" value={f.date_to} onChange={(e) => set('date_to', e.target.value)} /></Field>
            <Field label="Nhà xưởng"><select value={f.supplier} onChange={(e) => set('supplier', e.target.value)}><option value="">Tất cả xưởng</option>{d?.options.suppliers.map((s) => <option key={s}>{s}</option>)}</select></Field>
            <Button variant="secondary" aria-expanded={more} onClick={() => setMore(!more)}>Thêm bộ lọc{hidden.length > 0 && <span className="rounded-full bg-brand-100 px-1.5 text-xs font-bold text-brand-800">{hidden.length}</span>}<ChevronDown className={`h-4 w-4 transition ${more ? 'rotate-180' : ''}`} /></Button>
          </div>
          {more && <div className="filter-grid mt-3 border-t border-ink-100 pt-3">
            <Field label="Mã sản phẩm"><select value={f.sku} onChange={(e) => set('sku', e.target.value)}><option value="">Tất cả mã</option>{d?.options.skus.map((s) => <option key={s}>{s}</option>)}</select></Field>
            <Field label="Màu"><select value={f.color} onChange={(e) => set('color', e.target.value)}><option value="">Tất cả màu</option>{d?.options.colors.map((s) => <option key={s}>{s}</option>)}</select></Field>
            <Field label="Size"><select value={f.size} onChange={(e) => set('size', e.target.value)}><option value="">Tất cả size</option>{['S', 'M', 'L', 'XL'].map((s) => <option key={s}>{s}</option>)}</select></Field>
            <Field label="Giai đoạn lệnh"><select value={f.status} onChange={(e) => set('status', e.target.value)}><option value="">Tất cả</option>{d?.options.statuses.map((s) => <option key={s}>{s}</option>)}</select></Field>
            <Field label="Lệnh sản xuất" hint="Lọc mọi chỉ số, bảng và file xuất theo một lệnh."><select value={f.order} onChange={(e) => set('order', e.target.value)}><option value="">Tất cả lệnh</option>{d?.options.orders?.map((o) => <option key={o.id} value={o.code}>{o.code} · {o.supplier}</option>)}</select></Field>
          </div>}
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-ink-500">
            <span>{d && `Dữ liệu lúc ${fmtStamp(d.cutoff)} · trục ${d.basis_label.toLowerCase()}. ${d.note}`}</span>
            <Button size="sm" variant="ghost" onClick={() => setF(EMPTY)}>Xóa bộ lọc</Button>
          </div>
        </Card>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && (
          <>
            {d.alerts.length > 0 && (
              <Card title="Cảnh báo ưu tiên">
                <ul className="space-y-1 text-sm">{d.alerts.map((a) => <li key={a.code} className="flex items-start gap-2"><AlertTriangle className={`mt-0.5 h-4 w-4 shrink-0 ${a.severity === 'danger' ? 'text-rose-600' : 'text-amber-600'}`} /><Link className="min-w-0 underline" to={a.link}>{a.message}</Link></li>)}</ul>
              </Card>
            )}
            {GROUPS.map(([title, keys]) => (
              <section key={title} aria-label={title}>
                <h2 className="mb-2 text-sm font-bold text-ink-700">{title}</h2>
                <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                  {keys.map((k) => { const m = byKey.get(k); return m ? <MetricCard key={k} m={m} onOpen={() => setOpen(k)} /> : null })}
                </div>
              </section>
            ))}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
              <div className="min-w-0">
                <Card title="Xếp hạng xưởng (cùng bộ lọc)" padded={false}>
                  {!d.suppliers.length ? <div className="p-4"><Empty>Chưa đủ dữ liệu.</Empty></div> : (
                    <Table head={[{ label: 'Xưởng' }, { label: 'OTD SL', right: true }, { label: 'SL đến hạn', right: true }, { label: 'FPY', right: true }, { label: 'Đã kiểm', right: true }, { label: 'Lỗi còn mở', right: true }, { label: 'Tuổi nợ sửa (ngày)', right: true }]}>
                      {d.suppliers.map((s) => <tr key={s.supplier}><Td>{s.supplier}</Td><Td right>{s.otd_pct === null ? '—' : `${s.otd_pct}%`}</Td><Td right>{fmtNum(s.otd_due_qty)}</Td><Td right>{s.fpy_pct === null ? '—' : `${s.fpy_pct}%`}</Td><Td right>{fmtNum(s.checked)}</Td><Td right>{fmtNum(s.open_defects)}</Td><Td right>{s.oldest_rework_days ?? '—'}</Td></tr>)}
                    </Table>
                  )}
                  <p className="px-4 py-2 text-xs text-ink-500">So sánh kèm mẫu số: các xưởng làm loại hàng khác nhau thì tỷ lệ không so trực tiếp được.</p>
                </Card>
              </div>
              <div className="min-w-0 space-y-4">
                <Card title="Sản phẩm lỗi theo mã lỗi">
                  {!d.defect_codes.length ? <Empty>Chưa ghi nhận lỗi.</Empty> : <ul className="space-y-1 text-sm">{d.defect_codes.map((c) => <li key={c.code} className="flex justify-between gap-2"><Link className="underline" to={`/production/defects?defect_code=${c.code}`}>{c.code}</Link><b className="num">{fmtNum(c.units)} sp</b></li>)}</ul>}
                  <p className="mt-2 text-xs text-ink-500">Một sản phẩm có thể mang nhiều mã lỗi: không cộng các dòng thành số sản phẩm.</p>
                </Card>
                <Card title="Sản xuất mẫu (tách khỏi tiến độ lệnh)" actions={<Link className="text-sm font-semibold text-brand-700" to="/production/samples">Mở hồ sơ mẫu →</Link>}>
                  <ul className="space-y-1 text-sm">{SAMPLE_STATUSES.map((s) => <li key={s} className="flex justify-between"><Badge tone={SAMPLE_TONE[s]}>{s}</Badge><b className="num">{d.samples[s] ?? 0}</b></li>)}</ul>
                </Card>
              </div>
            </div>
          </>
        )}
      </div>
      {open && <DrillModal metric={open} filters={f} onClose={() => setOpen(null)} />}
    </>
  )
}

function MetricCard({ m, onOpen }: { m: Metric; onOpen: () => void }) {
  const detail = m.value === null ? m.note || 'Chưa đủ dữ liệu.' : m.denominator !== null ? `${fmtNum(m.numerator)} / ${fmtNum(m.denominator)}` : ''
  return (
    <Stat label={m.label} value={metricValue(m)} unit={m.value !== null && m.denominator === null ? m.unit : undefined} onClick={onOpen}
      tone={BAD.includes(m.key) && m.value ? 'bad' : undefined}
      sub={<>{detail}{m.excluded.count > 0 && `${detail ? ' · ' : ''}loại trừ ${fmtNum(m.excluded.count)}`}</>}
      info={<>{m.basis} Trục ngày: {m.date_axis}.{m.unit && ` Đơn vị: ${m.unit}.`}</>} />
  )
}

function DrillModal({ metric, filters, onClose }: { metric: string; filters: Record<string, string>; onClose: () => void }) {
  const [orderId, setOrderId] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const q = useQuery({ queryKey: ['production', 'dashboard-rows', metric, filters], queryFn: () => get<{ metric: Metric; rows: DrillRow[]; total_qty: number; total_base: number | null }>('/production/dashboard/rows', { ...filters, metric }) })
  const exportAs = (format: 'csv' | 'xlsx') => { setError(null); saveFile('/production/dashboard/export', `comsflow-${metric}.${format}`, { ...filters, metric, format }).catch(setError) }
  if (orderId) return <OrderDetailModal id={orderId} onClose={() => setOrderId(null)} />
  const m = q.data?.metric
  const ratio = q.data?.total_base != null
  return (
    <Modal open wide title={m ? `${m.label}: ${metricValue(m)}` : 'Dữ liệu nguồn'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error ?? error} />
      {m && q.data && (
        <div className="space-y-3 text-sm">
          <Notice tone="info">{m.basis} <b>Trục ngày: {m.date_axis}.</b>{m.excluded.count > 0 && <> Loại trừ {fmtNum(m.excluded.count)}: {Object.entries(m.excluded.reasons).map(([k, v]) => `${k} (${fmtNum(v)})`).join('; ')}.</>}</Notice>
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="secondary" onClick={() => exportAs('xlsx')}><Download className="h-3.5 w-3.5" />Xuất Excel</Button>
            <Button size="sm" variant="secondary" onClick={() => exportAs('csv')}>CSV</Button>
            <span><b>{fmtNum(q.data.rows.length)}</b> dòng · tổng <b className="num">{fmtNum(q.data.total_qty)}</b>{ratio && <> / <b className="num">{fmtNum(q.data.total_base)}</b></>}</span>
          </div>
          {!q.data.rows.length ? <Empty>{m.note || 'Không có dòng nguồn trong phạm vi này.'}</Empty> : (
            <Table head={[{ label: 'Xưởng' }, { label: 'Lệnh' }, { label: 'SKU' }, { label: 'Nguồn' }, { label: 'Ngày' }, { label: ratio ? 'Tử số' : 'SL', right: true }, ...(ratio ? [{ label: 'Mẫu số', right: true }] : []), { label: 'Ghi chú' }]}>
              {q.data.rows.slice(0, 500).map((r, i) => (
                <tr key={i}>
                  <Td>{r.supplier}</Td>
                  <Td>{r.order_id ? <button type="button" className="whitespace-nowrap font-semibold text-brand-700 underline" onClick={() => setOrderId(r.order_id)}>{r.order_code}</button> : 'Chưa đối chiếu lệnh'}</Td>
                  <Td className="min-w-32">{r.sku} · {r.color} · {r.size}</Td>
                  <Td className="text-xs">{r.receipt_number}{r.qc_code && <div><Link className="underline" to={`/production/qc?tab=lots`}>{r.qc_code}</Link></div>}{r.case_code && <div><Link className="underline" to={`/production/defects?case=${r.case_id}`}>{r.case_code}</Link></div>}</Td>
                  <Td className="whitespace-nowrap">{fmtDate(r.date)}</Td>
                  <Td right>{fmtNum(r.qty)}</Td>{ratio && <Td right>{fmtNum(r.base)}</Td>}
                  <Td className="min-w-40 text-xs text-ink-500">{r.flag === 'legacy_unassessed' && <Badge tone="amber">Chưa đánh giá</Badge>} {r.note}</Td>
                </tr>
              ))}
            </Table>
          )}
          {q.data.rows.length > 500 && <p className="text-xs text-ink-500">Đang hiện 500 dòng đầu; file xuất có đủ toàn bộ {fmtNum(q.data.rows.length)} dòng.</p>}
        </div>
      )}
    </Modal>
  )
}
