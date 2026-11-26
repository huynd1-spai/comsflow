// Shared filters, KPIs and charts of the sample report and the recorded-cost report (same numbers on both pages).
import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { SOURCE_LABEL, downloadFile, shortVnd, type ReportKoc, type SampleReport } from './marketing-ref-model'
import { Button, Card, Empty, ErrorBox, Notice, Stat, Table, Td } from './ui'

export const EMPTY_FILTERS = { preset: 'ALL', date_field: 'created_date', date_from: '', date_to: '', source: '', agency: '', owner: '', status: '', carrier: '', sku: '', q: '', grouping: 'auto' }
export type ReportFilters = typeof EMPTY_FILTERS
const PRESETS: [string, string][] = [['ALL', 'Tất cả'], ['TODAY', 'Hôm nay'], ['7D', '7 ngày'], ['30D', '30 ngày'], ['MONTH', 'Tháng này'], ['PREV_MONTH', 'Tháng trước'], ['QUARTER', 'Quý này'], ['CUSTOM', 'Tùy chỉnh']]
const COLORS = ['#eb690b', '#545454', '#0284c7', '#059669', '#d97706', '#7c3aed', '#e11d48', '#94a3b8']

export const useSampleReport = (f: ReportFilters) => useQuery({ queryKey: ['marketing', 'sample-report', f], queryFn: () => get<SampleReport>('/marketing/sample-report', f), placeholderData: (prev) => prev })

export function ReportFilterBar({ f, onChange, data }: { f: ReportFilters; onChange: (f: ReportFilters) => void; data?: SampleReport }) {
  const set = (k: keyof ReportFilters, v: string) => onChange({ ...f, [k]: v })
  const o = data?.options
  const select = (k: keyof ReportFilters, label: string, items: [string, string][]) => (
    <label className="field block"><span>{label}</span><select value={f[k]} onChange={(e) => set(k, e.target.value)}><option value="">Tất cả</option>{items.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
  )
  const list = (items: string[] | undefined): [string, string][] => (items ?? []).map((x) => [x, x])
  return (
    <Card title="Bộ lọc chung (KPI, biểu đồ, bảng và file xuất)" actions={<Button size="sm" variant="ghost" onClick={() => onChange(EMPTY_FILTERS)}>Đặt lại</Button>}>
      <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Khoảng thời gian">
        {PRESETS.map(([k, label]) => <Button key={k} size="sm" variant={f.preset === k ? 'primary' : 'secondary'} aria-pressed={f.preset === k} onClick={() => onChange({ ...f, preset: k, date_from: '', date_to: '' })}>{label}</Button>)}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="field block"><span>Loại ngày</span><select value={f.date_field} onChange={(e) => set('date_field', e.target.value)}><option value="created_date">Ngày tạo đơn</option><option value="ship_date">Ngày gửi hàng</option><option value="delivered_date">Ngày giao</option></select></label>
        {f.preset === 'CUSTOM' && <>
          <label className="field block"><span>Từ ngày</span><input type="date" value={f.date_from} max={f.date_to || undefined} onChange={(e) => set('date_from', e.target.value)} /></label>
          <label className="field block"><span>Đến ngày</span><input type="date" value={f.date_to} min={f.date_from || undefined} onChange={(e) => set('date_to', e.target.value)} /></label>
        </>}
        {select('source', 'Nguồn booking', ['SHOP', 'AGENCY', 'ORGANIC'].map((s) => [s, SOURCE_LABEL[s]]))}
        {select('agency', 'Agency', (o?.agencies ?? []).map((a) => [a.id, a.name]))}
        {select('owner', 'Phụ trách', list(o?.owners))}
        {select('status', 'Trạng thái đơn', list(o?.statuses))}
        {select('carrier', 'Hãng vận chuyển', list(o?.carriers))}
        {select('sku', 'SKU (đơn có chứa SKU, tính nguyên chi phí đơn)', list(o?.skus))}
        <label className="field block sm:col-span-2"><span>Tìm mã đơn, KOC, @TikTok, vận đơn</span><input type="search" value={f.q} onChange={(e) => set('q', e.target.value)} /></label>
      </div>
      <p className="mt-2 text-xs text-ink-500">{data?.from || data?.to ? `Khoảng: ${fmtDate(data.from)} → ${fmtDate(data.to)} (giờ Việt Nam)` : 'Toàn bộ thời gian'}</p>
    </Card>
  )
}

export function ReportWarnings({ d }: { d: SampleReport }) {
  const notes = [
    d.excluded_cancelled > 0 && `${d.excluded_cancelled} đơn mẫu đã hủy không được tính vào số tổng hợp.`,
    d.excluded_no_date > 0 && `${d.excluded_no_date} đơn không có ngày đang lọc nên đã bị loại.`,
    d.missing_date > 0 && `${d.missing_date} đơn trong kết quả chưa có ngày để vẽ biểu đồ thời gian.`,
    d.missing_cost_orders > 0 && `${d.missing_cost_orders} đơn có dòng chưa có giá vốn (đang tính 0, tổng chi phí thấp hơn thực tế).`,
    d.fee_mode === 'linked-only' && 'Đang lọc: phí booking / Agency chỉ cộng cho booking có đơn mẫu trong kết quả, mỗi booking một lần.',
    d.fee_mode === 'linked-only' && d.unlinked_fee > 0 && `${fmtVnd(d.unlinked_fee)} phí của ${d.unlinked_bookings} booking không gắn đơn trong kết quả (không cộng vào tổng).`,
    d.fee_mode === 'all-bookings' && d.unallocated_fee > 0 && `${fmtVnd(d.unallocated_fee)} phí booking chưa gắn đơn mẫu: đã nằm trong tổng, chưa phân bổ cho KOC.`,
  ].filter(Boolean) as string[]
  return notes.length ? <Notice tone="warning"><ul className="space-y-0.5">{notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice> : null
}

export function ReportKpis({ d, budget }: { d: SampleReport; budget?: boolean }) {
  const k = d.kpis
  const items: [string, string, string?][] = budget
    ? [['Tổng chi phí ghi nhận', fmtVnd(k.total), `Đã trả (thanh toán): ${fmtVnd(k.paid)}`], ['Giá vốn hàng mẫu', fmtVnd(k.goods_cost)], ['Phí vận chuyển', fmtVnd(k.ship_cost)], ['Đóng gói và khác', fmtVnd(k.extra_cost)],
      ['Booking fee', fmtVnd(k.booking_fee)], ['Phí Agency', fmtVnd(k.agency_fee)], ['Chi phí / đơn mẫu', fmtVnd(k.avg_per_order)], ['Chi phí / KOC', fmtVnd(k.avg_per_koc)]]
    : [['Đơn hàng mẫu', fmtNum(k.orders)], ['KOC nhận mẫu', fmtNum(k.kocs)], ['Số sản phẩm gửi', fmtNum(k.units)], ['Giá vốn hàng mẫu', fmtVnd(k.goods_cost)],
      ['Phí vận chuyển', fmtVnd(k.ship_cost)], ['Đóng gói và khác', fmtVnd(k.extra_cost)], ['Chi phí ghi nhận', fmtVnd(k.total), 'Gồm phí booking / Agency theo quy tắc phân bổ'], ['Chi phí / KOC', fmtVnd(k.avg_per_koc)]]
  return <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{items.map(([label, value, sub]) => <Stat key={label} label={label} value={value} sub={sub} />)}</div>
}

function BarList({ rows, format }: { rows: { label: React.ReactNode; value: number; key: string }[]; format: (v: number) => string }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  return (
    <ul className="space-y-1.5 text-sm">
      {rows.map((r) => <li key={r.key}><div className="flex justify-between gap-2"><span className="truncate">{r.label}</span><span className="num shrink-0 font-medium">{format(r.value)}</span></div><div className="h-1.5 rounded-full bg-ink-100"><div className="h-full rounded-full bg-brand-500" style={{ width: `${(100 * r.value) / max}%` }} /></div></li>)}
    </ul>
  )
}

export function ReportCharts({ d, f, onChange, budget }: { d: SampleReport; f: ReportFilters; onChange: (f: ReportFilters) => void; budget?: boolean }) {
  const [metric, setMetric] = useState<'units' | 'orders' | 'total'>(budget ? 'total' : 'units')
  const [skuMetric, setSkuMetric] = useState<'qty' | 'cost' | 'orders'>('qty')
  const [top, setTop] = useState<'total' | 'units' | 'orders'>('total')
  const sorted = [...d.skus].filter((s) => s[skuMetric] > 0).sort((a, b) => b[skuMetric] - a[skuMetric])
  const pie = [...sorted.slice(0, 7).map((s) => ({ name: s.sku, value: s[skuMetric] })), ...(sorted.length > 7 ? [{ name: 'Khác', value: sorted.slice(7).reduce((a, s) => a + s[skuMetric], 0) }] : [])]
  const pieTotal = pie.reduce((a, s) => a + s.value, 0)
  const topKocs = [...d.kocs].sort((a, b) => b[top] - a[top]).slice(0, 10)
  const toggle = <T extends string>(value: T, set: (v: T) => void, options: [T, string][]) => <span className="flex flex-wrap gap-1">{options.map(([k, l]) => <Button key={k} size="sm" variant={value === k ? 'primary' : 'ghost'} aria-pressed={value === k} onClick={() => set(k)}>{l}</Button>)}</span>
  const cost: [string, number][] = [['Giá vốn mẫu', d.kpis.goods_cost], ['Vận chuyển', d.kpis.ship_cost], ['Đóng gói và khác', d.kpis.extra_cost], ['Booking fee', d.kpis.booking_fee], ['Phí Agency', d.kpis.agency_fee]]
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card className="xl:col-span-2" title={budget ? 'Chi phí đơn mẫu và hàng gửi theo thời gian' : 'Mẫu gửi KOC theo thời gian'}
        actions={<>{toggle(metric, setMetric, [['units', 'Số sản phẩm'], ['orders', 'Số đơn'], ['total', 'Chi phí đơn mẫu']])}<select className="!w-auto" aria-label="Gộp theo" value={f.grouping} onChange={(e) => onChange({ ...f, grouping: e.target.value })}><option value="auto">Tự động</option><option value="day">Ngày</option><option value="week">Tuần</option><option value="month">Tháng</option></select></>}>
        {d.timeline.length === 0 ? <Empty>Chưa có dữ liệu theo thời gian.</Empty> : (
          <div className="h-64" role="img" aria-label="Biểu đồ theo thời gian"><ResponsiveContainer width="100%" height="100%"><LineChart data={d.timeline}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="key" tick={{ fontSize: 11 }} /><YAxis width={56} tickFormatter={(v) => shortVnd(Number(v))} /><Tooltip formatter={(v) => fmtNum(Number(v))} /><Line type="monotone" dataKey={metric} name={metric === 'units' ? 'Sản phẩm' : metric === 'orders' ? 'Đơn' : 'Chi phí'} stroke="#eb690b" strokeWidth={2} dot={d.timeline.length < 30} /></LineChart></ResponsiveContainer></div>
        )}
        <p className="mt-1 text-xs text-ink-500">Gộp theo {d.grouping === 'month' ? 'tháng' : d.grouping === 'week' ? 'tuần' : 'ngày'}. Phí booking không được gán theo ngày.</p>
      </Card>
      <Card title="Tỷ trọng SKU gửi" actions={toggle(skuMetric, setSkuMetric, [['qty', 'Số lượng'], ['cost', 'Giá vốn'], ['orders', 'Số đơn']])}>
        {pie.length === 0 ? <Empty>Chưa có dữ liệu SKU.</Empty> : (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="h-52" role="img" aria-label="Biểu đồ tròn tỷ trọng SKU"><ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={pie} dataKey="value" nameKey="name" innerRadius={45} outerRadius={80}>{pie.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}</Pie><Tooltip formatter={(v) => fmtNum(Number(v))} /></PieChart></ResponsiveContainer></div>
            <ul className="space-y-1 text-xs">{pie.map((s, i) => <li key={s.name} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: COLORS[i % COLORS.length] }} /><span className="truncate">{s.name}</span><span className="num ml-auto">{fmtNum(s.value)} · {((100 * s.value) / pieTotal).toFixed(1)}%</span></li>)}</ul>
          </div>
        )}
        {skuMetric === 'orders' && <p className="mt-1 text-xs text-ink-500">Một đơn có nhiều SKU được đếm ở nhiều nhóm.</p>}
      </Card>
      <Card title="Top 10 KOC nhận mẫu" actions={toggle(top, setTop, [['total', 'Chi phí'], ['units', 'Số sản phẩm'], ['orders', 'Số đơn']])}>
        {topKocs.length === 0 ? <Empty>Chưa có KOC nhận mẫu.</Empty> : <BarList format={top === 'total' ? fmtVnd : fmtNum} rows={topKocs.map((k) => ({ key: k.koc_id, value: k[top], label: <Link to={`/marketing/kocs/${k.koc_id}`} className="text-brand-700 hover:underline">{k.name}</Link> }))} />}
      </Card>
      {budget ? (
        <Card title="Cơ cấu chi phí">
          <div className="h-56" role="img" aria-label="Biểu đồ cơ cấu chi phí"><ResponsiveContainer width="100%" height="100%"><BarChart data={cost.map(([name, value]) => ({ name, value }))} layout="vertical"><CartesianGrid strokeDasharray="3 3" horizontal={false} /><XAxis type="number" tickFormatter={(v) => shortVnd(Number(v))} /><YAxis type="category" dataKey="name" width={110} tick={{ fontSize: 11 }} /><Tooltip formatter={(v) => fmtVnd(Number(v))} /><Bar dataKey="value" name="Chi phí" fill="#eb690b" /></BarChart></ResponsiveContainer></div>
        </Card>
      ) : (
        <Card title="Số đơn mẫu theo tỉnh / thành">
          {d.cities.length === 0 ? <Empty>Chưa có dữ liệu.</Empty> : <BarList format={fmtNum} rows={d.cities.slice(0, 8).map((c) => ({ key: c.name, label: c.name, value: c.count }))} />}
        </Card>
      )}
    </div>
  )
}

export function KocSummaryTable({ rows }: { rows: ReportKoc[] }) {
  const [page, setPage] = useState(1)
  const pages = Math.max(1, Math.ceil(rows.length / 20))
  const current = Math.min(page, pages)
  if (!rows.length) return <div className="p-4"><Empty>Không có KOC phù hợp.</Empty></div>
  return (
    <>
      <Table head={[{ label: 'KOC' }, { label: 'Nguồn' }, { label: 'Phụ trách' }, { label: 'Đơn', right: true }, { label: 'Sản phẩm', right: true }, { label: 'Giá vốn', right: true }, { label: 'Ship', right: true }, { label: 'Đóng gói / khác', right: true }, { label: 'Phí liên kết', right: true }, { label: 'Thành tiền', right: true }]}>
        {rows.slice((current - 1) * 20, current * 20).map((k) => (
          <tr key={k.koc_id}><Td><Link to={`/marketing/kocs/${k.koc_id}`} className="font-medium text-brand-700 hover:underline">{k.name}</Link><div className="text-xs text-ink-500">{k.username ? `@${k.username}` : ''}</div></Td>
            <Td>{SOURCE_LABEL[k.source]}{k.agency && <div className="text-xs text-ink-500">{k.agency}</div>}</Td><Td>{k.owner || '—'}</Td><Td right>{fmtNum(k.orders)}</Td><Td right>{fmtNum(k.units)}</Td><Td right>{fmtNum(k.goods_cost)}</Td><Td right>{fmtNum(k.ship_cost)}</Td><Td right>{fmtNum(k.extra_cost)}</Td><Td right>{fmtNum(k.fee)}</Td><Td right className="font-semibold">{fmtNum(k.total)}</Td></tr>
        ))}
      </Table>
      <Pager page={current} pages={pages} onChange={setPage} total={`${rows.length} KOC`} />
    </>
  )
}

export function Pager({ page, pages, total, onChange }: { page: number; pages: number; total: string; onChange: (p: number) => void }) {
  return <div className="flex items-center justify-between gap-2 px-4 py-2 text-sm text-ink-500"><span>{total}</span><span className="flex items-center gap-2"><Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => onChange(page - 1)}>Trước</Button>Trang {page}/{pages}<Button size="sm" variant="secondary" disabled={page >= pages} onClick={() => onChange(page + 1)}>Sau</Button></span></div>
}

export function ExportReportButton({ kind, filters, label }: { kind: 'budget' | 'samples'; filters: ReportFilters; label: string }) {
  const [error, setError] = useState<unknown>(null)
  return (
    <>
      <Button variant="secondary" onClick={() => { setError(null); downloadFile('/marketing/sample-report/export', { ...filters, kind }, kind === 'budget' ? 'ngan-sach-hang-mau.xlsx' : 'don-hang-mau.xlsx').catch(setError) }}><Download className="h-4 w-4" />{label}</Button>
      <ErrorBox error={error} />
    </>
  )
}
