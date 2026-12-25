// "00 Báo cáo tổng quan": the module's landing page. Every figure opens its source rows and exports them with the same
// filters. Sample progress is shown apart from production-order progress.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlertTriangle, Calendar, CalendarClock, ChevronDown, ClipboardCheck, ClipboardList, Download, SlidersHorizontal, Wrench } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { OrderDetailModal } from '../../components/production-order-detail'
import { WeeklyChart } from '../../components/production-dashboard-weeks'
import { addDays, saveFile, today } from '../../components/production-parts'
import { SAMPLE_STATUSES, SAMPLE_TONE, type DashboardData, type DrillRow, type Metric } from '../../components/production-quality-model'
import { Badge, Button, buttonClass, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Segmented, Select, Spinner, Table, Td, Stat, toOptions } from '../../components/ui'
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

/** The five steps a quantity goes through; each opens its source rows. */
const FLOW = ['ordered', 'received_new', 'pending_qc', 'accepted', 'pending_delivery']
const ASIDE = ['rework_open', 'rejected', 'open_defects', 'otd_qty', 'fpy', 'defect_rate']
const ALERT_LOOK: Record<string, [typeof AlertTriangle, string]> = {
  late_batches: [CalendarClock, 'Xem lệnh'], qc_blocked: [ClipboardCheck, 'Mở QC'], missing_standard: [ClipboardList, 'Xem lệnh'], late_cases: [Wrench, 'Xem hàng lỗi'],
}

type Range = 'all' | '7' | '30' | 'month' | 'custom'
function rangeDates(range: Range): [string, string] {
  if (range === '7') return [addDays(today(), -6), today()]
  if (range === '30') return [addDays(today(), -29), today()]
  return [`${today().slice(0, 8)}01`, today()] // this month
}
function rangeOf(from: string, to: string): Range {
  if (!from && !to) return 'all'
  return (['7', '30', 'month'] as const).find((r) => { const [a, b] = rangeDates(r); return a === from && b === to }) ?? 'custom'
}

export default function ProductionDashboard() {
  const [f, setF] = useKept('ProductionDashboard.f', EMPTY)
  const [open, setOpen] = useState<string | null>(null)
  const [more, setMore] = useKept('ProductionDashboard.more', false)
  const [custom, setCustom] = useState(() => rangeOf(f.date_from, f.date_to) === 'custom')
  const [error, setError] = useState<unknown>(null)
  const q = useQuery({ queryKey: ['production', 'dashboard', f], queryFn: () => get<DashboardData>('/production/dashboard', f), placeholderData: keepPreviousData })
  const d = q.data
  const byKey = new Map(d?.metrics.map((m) => [m.key, m]))
  const hidden = (['sku', 'color', 'size', 'status', 'order'] as const).filter((k) => f[k])
  const set = (k: keyof typeof EMPTY, v: string) => setF((x) => ({ ...x, [k]: v }))
  const range: Range = custom ? 'custom' : rangeOf(f.date_from, f.date_to)
  const pickRange = (r: Range) => {
    setCustom(r === 'custom')
    if (r === 'custom') return
    const [date_from, date_to] = r === 'all' ? ['', ''] : rangeDates(r)
    setF((x) => ({ ...x, date_from, date_to }))
  }
  const ordered = byKey.get('ordered')?.value
  const dirty = JSON.stringify(f) !== JSON.stringify(EMPTY)
  const exportAll = () => { setError(null); saveFile('/production/dashboard/export', 'comsflow-ordered.xlsx', { ...f, metric: 'ordered', format: 'xlsx' }).catch(setError) }

  return (
    <>
      <PageHeader title="Tổng quan sản xuất" subtitle={d ? `Dữ liệu lúc ${fmtStamp(d.cutoff)} · trục ${d.basis_label.toLowerCase()}. Bấm một con số để xem dữ liệu nguồn.` : 'Bấm một con số để xem dữ liệu nguồn.'}
        actions={<Button variant="secondary" onClick={exportAll} title="Xuất các dòng của Tổng SL đặt theo bộ lọc đang chọn"><Download className="h-4 w-4" />Xuất Excel</Button>} />
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Segmented label="Khoảng ngày" value={range} onChange={pickRange} options={[['all', 'Tất cả'], ['7', '7 ngày'], ['30', '30 ngày'], ['month', 'Tháng này'], ['custom', <><Calendar className="h-4 w-4" aria-hidden />Tùy chọn</>]]} />
          {range === 'custom' && <span className="flex items-center gap-1.5">
            <input type="date" className="!w-[150px]" aria-label="Từ ngày" value={f.date_from} max={f.date_to || undefined} onChange={(e) => set('date_from', e.target.value)} />
            <span className="text-ink-500">–</span>
            <input type="date" className="!w-[150px]" aria-label="Đến ngày" value={f.date_to} min={f.date_from || undefined} onChange={(e) => set('date_to', e.target.value)} />
          </span>}
          <Select prefix="Theo" label="Trục ngày" value={f.basis} onChange={(v) => set('basis', v)} options={[{ value: 'order', label: 'Ngày lập lệnh' }, { value: 'receipt', label: 'Ngày nhận hàng' }, { value: 'qc', label: 'Ngày duyệt QC' }]} />
          <Select prefix="Xưởng" search value={f.supplier} onChange={(v) => set('supplier', v)} options={toOptions(d?.options.suppliers, 'Tất cả')} />
          <Button variant="secondary" size="sm" aria-expanded={more || hidden.length > 0} onClick={() => setMore(!more)}><SlidersHorizontal className="h-4 w-4" />Thêm bộ lọc{hidden.length > 0 && <span className="rounded-full bg-brand-100 px-1.5 text-xs font-bold text-brand-800">{hidden.length}</span>}</Button>
          {(more || hidden.length > 0) && <>
            <Select prefix="Mã" search value={f.sku} onChange={(v) => set('sku', v)} options={toOptions(d?.options.skus, 'Tất cả')} />
            <Select prefix="Màu" search value={f.color} onChange={(v) => set('color', v)} options={toOptions(d?.options.colors, 'Tất cả')} />
            <Select prefix="Size" value={f.size} onChange={(v) => set('size', v)} options={toOptions(['S', 'M', 'L', 'XL'], 'Tất cả')} />
            <Select prefix="Giai đoạn" value={f.status} onChange={(v) => set('status', v)} options={toOptions(d?.options.statuses, 'Tất cả')} />
            <Select prefix="Lệnh" search value={f.order} onChange={(v) => set('order', v)} options={[{ value: '', label: 'Tất cả' }, ...(d?.options.orders?.map((o) => ({ value: o.code, label: o.code, hint: o.supplier })) ?? [])]} />
          </>}
          {dirty && <Button size="sm" variant="ghost" onClick={() => { setF(EMPTY); setCustom(false) }}>Xóa lọc</Button>}
        </div>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        <ErrorBox error={error} />
        {q.isLoading && <Spinner />}
        {d && (
          <>
            <section aria-label="Dòng sản lượng" className="overflow-hidden rounded-xl border border-ink-100 bg-white shadow-sm">
              <div className="grid grid-cols-2 gap-px bg-ink-100 md:grid-cols-5">
                {FLOW.map((k) => {
                  const m = byKey.get(k)
                  if (!m) return null
                  const share = ordered && m.value !== null ? Math.min(100, (m.value / ordered) * 100) : 0
                  return (
                    <button key={k} type="button" onClick={() => setOpen(k)} className="min-w-0 bg-white px-4 pb-4 pt-3.5 text-left transition last:col-span-2 hover:bg-subtle md:last:col-span-1">
                      <span className="block truncate text-[13px] text-ink-500">{m.label}</span>
                      <span className="block text-2xl font-bold leading-8 tracking-tight">{metricValue(m)}{m.value !== null && <small className="ml-1 text-[13px] font-medium tracking-normal text-ink-500">{m.unit}</small>}</span>
                      <span className="mt-2 block h-1.5 overflow-hidden rounded-full bg-muted" title={m.value === null ? undefined : `${fmtNum(Math.round(share))}% tổng đặt`}><span className="block h-full rounded-full bg-brand-500" style={{ width: `${share}%` }} /></span>
                    </button>
                  )
                })}
              </div>
              <div className="flex flex-wrap gap-x-7 gap-y-1 border-t border-ink-100 bg-subtle px-4 py-2.5 text-[13.5px]">
                {ASIDE.map((k) => { const m = byKey.get(k); return m ? <button key={k} type="button" onClick={() => setOpen(k)} className="text-ink-500 hover:underline">{m.label} <b className={BAD.includes(k) && m.value ? 'text-danger' : 'text-ink-900'}>{metricValue(m)}</b></button> : null })}
              </div>
            </section>

            <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
              <Card title="Cần xử lý hôm nay" padded={false}>
                {!d.alerts.length ? <div className="p-4"><Empty>Không có việc quá hạn hay đang treo.</Empty></div> : (
                  <ul className="divide-y divide-ink-100">
                    {d.alerts.map((a) => {
                      const [I, action] = ALERT_LOOK[a.code] ?? [AlertTriangle, 'Mở']
                      return (
                        <li key={a.code} className="flex flex-wrap items-center gap-3 px-4 py-3 sm:flex-nowrap sm:px-5">
                          <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-[10px] ${a.severity === 'danger' ? 'bg-danger-bg text-danger' : 'bg-warning-bg text-warning'}`}><I className="h-[18px] w-[18px]" aria-hidden /></span>
                          <span className="min-w-0 flex-1 font-medium">{a.message}</span>
                          <Link to={a.link} className={buttonClass('secondary', 'sm')}>{action}</Link>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </Card>
              <Card title="Lỗi theo mã">
                {!d.defect_codes.length ? <Empty>Chưa ghi nhận lỗi.</Empty> : (
                  <ul className="space-y-1">
                    {d.defect_codes.map((c) => (
                      <li key={c.code}>
                        <Link to={`/production/defects?defect_code=${c.code}`} className="grid grid-cols-[minmax(0,8rem)_minmax(0,1fr)_auto] items-center gap-2.5 rounded-lg py-1 text-[13.5px] hover:bg-subtle">
                          <span className="truncate">{c.code}</span>
                          <span className="h-[7px] overflow-hidden rounded-full bg-muted"><span className="block h-full rounded-full bg-brand-500" style={{ width: `${(c.units / d.defect_codes[0].units) * 100}%` }} /></span>
                          <b className="min-w-10 text-right">{fmtNum(c.units)}</b>
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="mt-2 text-xs text-ink-500">Một sản phẩm có thể mang nhiều mã lỗi: không cộng các dòng thành số sản phẩm.</p>
              </Card>
            </div>

            {f.basis === 'order' && <WeeklyChart filters={f} />}

            <Card title="Xếp hạng xưởng" description="Cùng bộ lọc. Các xưởng làm loại hàng khác nhau thì tỷ lệ không so trực tiếp được." padded={false}>
              {!d.suppliers.length ? <div className="p-4"><Empty>Chưa đủ dữ liệu.</Empty></div> : (
                <Table stack head={[{ label: 'Xưởng' }, { label: 'SL đến hạn', right: true }, { label: 'Giao đúng hạn', className: 'w-[28%]' }, { label: 'Đạt lần đầu', right: true }, { label: 'Đã kiểm', right: true }, { label: 'Lỗi còn mở', right: true }, { label: 'Tuổi nợ sửa (ngày)', right: true }]}>
                  {[...d.suppliers].sort((a, b) => (b.otd_pct ?? -1) - (a.otd_pct ?? -1)).map((s) => (
                    <tr key={s.supplier}>
                      <Td className="cell-full font-semibold">{s.supplier}</Td>
                      <Td right label="SL đến hạn">{fmtNum(s.otd_due_qty)}</Td>
                      <Td label="Giao đúng hạn">{s.otd_pct === null ? '—' : (
                        <span className="flex items-center gap-2.5"><span className="h-[7px] min-w-16 flex-1 overflow-hidden rounded-full bg-muted"><span className={`block h-full rounded-full ${s.otd_pct >= 90 ? 'bg-success' : s.otd_pct >= 80 ? 'bg-[#d99a0b]' : 'bg-danger'}`} style={{ width: `${Math.min(100, s.otd_pct)}%` }} /></span><b>{s.otd_pct}%</b></span>
                      )}</Td>
                      <Td right label="Đạt lần đầu">{s.fpy_pct === null ? '—' : `${s.fpy_pct}%`}</Td>
                      <Td right label="Đã kiểm">{fmtNum(s.checked)}</Td>
                      <Td right label="Lỗi còn mở">{fmtNum(s.open_defects)}</Td>
                      <Td right label="Tuổi nợ sửa">{s.oldest_rework_days ?? '—'}</Td>
                    </tr>
                  ))}
                </Table>
              )}
            </Card>

            <Card title="Sản xuất mẫu" description="Tách khỏi tiến độ lệnh." actions={<Link className="text-sm font-semibold text-brand-700 hover:underline" to="/production/samples">Mở hồ sơ mẫu</Link>}>
              <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm">{SAMPLE_STATUSES.map((s) => <li key={s} className="flex items-center gap-2"><Badge tone={SAMPLE_TONE[s]}>{s}</Badge><b>{d.samples[s] ?? 0}</b></li>)}</ul>
            </Card>

            <details className="group rounded-xl border border-ink-100 bg-white shadow-sm">
              <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-3.5 font-semibold [&::-webkit-details-marker]:hidden"><ChevronDown className="h-4 w-4 transition group-open:rotate-180" aria-hidden />Tất cả chỉ số</summary>
              <div className="space-y-5 border-t border-ink-100 p-4 sm:p-5">
                {GROUPS.map(([title, keys]) => (
                  <section key={title} aria-label={title}>
                    <h2 className="mb-2 text-[13px] font-bold text-ink-700">{title}</h2>
                    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                      {keys.map((k) => { const m = byKey.get(k); return m ? <MetricCard key={k} m={m} onOpen={() => setOpen(k)} /> : null })}
                    </div>
                  </section>
                ))}
                <p className="text-xs text-ink-500">{d.note}</p>
              </div>
            </details>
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
