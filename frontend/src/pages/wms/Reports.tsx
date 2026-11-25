import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import type { ReactNode } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { downloadText, fmtAge, toCsv, type Bucket, type StatsData } from '../../components/wms-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'

const C = { accepted: '#059669', duplicate: '#f59e0b', rejected: '#e11d48', handed: '#059669', backlog: '#f59e0b', brand: '#eb690b' }
const shortDay = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`

function Chart({ title, children, empty }: { title: string; children: ReactNode; empty?: boolean }) {
  return (
    <Card title={title}>
      {empty ? <Empty>Chưa có dữ liệu quét trong kỳ.</Empty> : <div className="h-64 w-full" role="img" aria-label={title}>{children}</div>}
    </Card>
  )
}

function BucketBars({ data }: { data: ({ name: string } & Bucket)[] }) {
  return (
    <ResponsiveContainer>
      <BarChart data={data} layout="vertical" margin={{ left: 8, right: 16 }}>
        <CartesianGrid strokeDasharray="3 3" horizontal={false} />
        <XAxis type="number" allowDecimals={false} />
        <YAxis type="category" dataKey="name" width={110} tick={{ fontSize: 12 }} />
        <Tooltip />
        <Legend />
        <Bar dataKey="accepted" name="Đã quét" stackId="a" fill={C.accepted} />
        <Bar dataKey="duplicate" name="Trùng" stackId="a" fill={C.duplicate} />
        <Bar dataKey="rejected" name="Từ chối / không thấy" stackId="a" fill={C.rejected} />
      </BarChart>
    </ResponsiveContainer>
  )
}

function BucketTable({ rows, label }: { rows: ({ name: string } & Bucket)[]; label: string }) {
  if (!rows.length) return null
  return (
    <Table head={[{ label }, { label: 'Đã quét', right: true }, { label: 'Trùng', right: true }, { label: 'Từ chối', right: true }, { label: 'Tổng lượt', right: true }]}>
      {rows.map((r) => <tr key={r.name}><Td>{r.name}</Td><Td right>{fmtNum(r.accepted)}</Td><Td right>{fmtNum(r.duplicate)}</Td><Td right>{fmtNum(r.rejected)}</Td><Td right>{fmtNum(r.total)}</Td></tr>)}
    </Table>
  )
}

export default function WmsReports() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['wms', 'stats', from, to], queryFn: () => get<StatsData>('/wms/stats', { date_from: from, date_to: to }) })
  const d = q.data
  const none = !d || d.totals.total === 0
  const perDay = (d?.per_day ?? []).map((x) => ({ ...x, label: shortDay(x.date), dupRate: x.total ? Math.round((x.duplicate / x.total) * 1000) / 10 : 0 }))

  function exportCsv() {
    if (!d) return
    downloadText(`bao-cao-kho_${from}_${to}.csv`, toCsv([
      ['Ngày', 'Đã quét', 'Trùng', 'Từ chối/không thấy', 'Tổng lượt'],
      ...d.per_day.map((x) => [x.date, x.accepted, x.duplicate, x.rejected, x.total]),
      [], ['Nhân viên', 'Đã quét', 'Trùng', 'Từ chối', 'Tổng lượt'], ...d.per_staff.map((x) => [x.name, x.accepted, x.duplicate, x.rejected, x.total]),
      [], ['Ca', 'Đã quét', 'Trùng', 'Từ chối', 'Tổng lượt'], ...d.per_shift.map((x) => [x.name, x.accepted, x.duplicate, x.rejected, x.total]),
      [], ['ĐVVC', 'Đã quét', 'Đã bàn giao', 'Tồn'], ...d.per_carrier.map((x) => [x.name, x.scanned, x.handed_over, x.backlog]),
      [], ['Kho', 'Đã quét', 'Trùng', 'Từ chối', 'Tổng lượt'], ...d.per_warehouse.map((x) => [x.name, x.accepted, x.duplicate, x.rejected, x.total]),
    ]))
  }

  return (
    <>
      <PageHeader title="Báo cáo & thống kê" subtitle={`Kỳ ${fmtDate(from)} – ${fmtDate(to)} (giờ Việt Nam).`}
        actions={<Button variant="secondary" onClick={exportCsv} disabled={!d}><Download className="h-4 w-4" />Xuất CSV</Button>} />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && (
        <div className="space-y-4">
          <section aria-label="Chỉ số chính" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Vận đơn đã quét" value={fmtNum(d.totals.accepted)} sub={`${fmtNum(d.totals.total)} lượt quét (gồm trùng, từ chối)`} tone="good" />
            <Stat label="Tỷ lệ quét trùng" value={fmtPct(d.totals.duplicate_rate)} sub={`${fmtNum(d.totals.duplicate)} lượt trùng`} tone={d.totals.duplicate_rate > 0.05 ? 'bad' : 'neutral'} />
            <Stat label="Tỷ lệ chưa gắn đơn" value={fmtPct(d.totals.unmatched_rate)} sub={`${fmtNum(d.totals.unlinked_parcels)} / ${fmtNum(d.totals.scanned_parcels)} vận đơn đã quét`} tone={d.totals.unmatched_rate > 0.1 ? 'bad' : 'neutral'} />
            <Stat label="TB từ quét đến bàn giao" value={d.avg_hours_scan_to_handover == null ? '—' : fmtAge(d.avg_hours_scan_to_handover)} sub="Các kiện bàn giao trong kỳ" />
            <Stat label="Phiếu bàn giao đã xác nhận" value={fmtNum(d.handovers.count)} sub={`${fmtNum(d.handovers.expected)} kiện quét · ${fmtNum(d.handovers.carrier_count)} kiện VC nhận`} />
            <Stat label="Kiện chênh lệch bàn giao" value={fmtNum(d.handovers.discrepancy_abs)} sub={`${fmtNum(d.handovers.with_discrepancy)} phiếu lệch · ròng ${d.handovers.discrepancy_net > 0 ? '+' : ''}${fmtNum(d.handovers.discrepancy_net)}`} tone={d.handovers.discrepancy_abs ? 'bad' : 'neutral'} />
          </section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Chart title="Lượt quét theo ngày" empty={none}>
              <ResponsiveContainer>
                <BarChart data={perDay}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} interval="preserveStartEnd" />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="accepted" name="Đã quét" stackId="a" fill={C.accepted} />
                  <Bar dataKey="duplicate" name="Trùng" stackId="a" fill={C.duplicate} />
                  <Bar dataKey="rejected" name="Từ chối / không thấy" stackId="a" fill={C.rejected} />
                </BarChart>
              </ResponsiveContainer>
            </Chart>
            <Chart title="Tỷ lệ quét trùng theo ngày (%)" empty={none}>
              <ResponsiveContainer>
                <LineChart data={perDay}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} interval="preserveStartEnd" />
                  <YAxis unit="%" />
                  <Tooltip formatter={(v) => `${v}%`} />
                  <Line type="monotone" dataKey="dupRate" name="Tỷ lệ trùng" stroke={C.brand} strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </Chart>
            <Chart title="Theo nhân viên" empty={d.per_staff.length === 0}><BucketBars data={d.per_staff} /></Chart>
            <Chart title="Theo ca làm việc" empty={d.per_shift.length === 0}><BucketBars data={d.per_shift} /></Chart>
            <Chart title="Theo đơn vị vận chuyển (số kiện đã quét trong kỳ)" empty={d.per_carrier.length === 0}>
              <ResponsiveContainer>
                <BarChart data={d.per_carrier} layout="vertical" margin={{ left: 8, right: 16 }}>
                  <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                  <XAxis type="number" allowDecimals={false} />
                  <YAxis type="category" dataKey="name" width={110} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="handed_over" name="Đã bàn giao" stackId="a" fill={C.handed} />
                  <Bar dataKey="backlog" name="Chưa bàn giao" stackId="a" fill={C.backlog} />
                </BarChart>
              </ResponsiveContainer>
            </Chart>
            <Chart title="Theo kho" empty={d.per_warehouse.length === 0}><BucketBars data={d.per_warehouse} /></Chart>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Chi tiết theo nhân viên" padded={false}><div className="p-4">{d.per_staff.length ? <BucketTable rows={d.per_staff} label="Nhân viên" /> : <Empty>Chưa có dữ liệu.</Empty>}</div></Card>
            <Card title="Chi tiết theo ca" padded={false}><div className="p-4">{d.per_shift.length ? <BucketTable rows={d.per_shift} label="Ca" /> : <Empty>Chưa có dữ liệu.</Empty>}</div></Card>
            <Card title="Chi tiết theo đơn vị vận chuyển" padded={false}>
              <div className="p-4">{d.per_carrier.length ? (
                <Table head={[{ label: 'ĐVVC' }, { label: 'Đã quét', right: true }, { label: 'Đã bàn giao', right: true }, { label: 'Chưa bàn giao', right: true }]}>
                  {d.per_carrier.map((r) => <tr key={r.name}><Td>{r.name}</Td><Td right>{fmtNum(r.scanned)}</Td><Td right>{fmtNum(r.handed_over)}</Td><Td right>{fmtNum(r.backlog)}</Td></tr>)}
                </Table>
              ) : <Empty>Chưa có dữ liệu.</Empty>}</div>
            </Card>
            <Card title="ĐVVC chậm nhất: tồn chưa bàn giao (hiện tại)" padded={false}>
              <div className="p-4">{d.slow_carriers.length ? (
                <Table head={[{ label: 'ĐVVC' }, { label: 'Kiện tồn', right: true }, { label: 'Kiện lâu nhất' }, { label: 'Tồn TB' }]}>
                  {d.slow_carriers.map((r) => <tr key={r.name}><Td>{r.name}</Td><Td right>{fmtNum(r.backlog)}</Td><Td className={(r.oldest_hours ?? 0) > 72 ? 'font-medium text-rose-700' : ''}>{fmtAge(r.oldest_hours)}</Td><Td>{fmtAge(r.avg_hours)}</Td></tr>)}
                </Table>
              ) : <Empty>Không có kiện nào đang tồn chưa bàn giao.</Empty>}</div>
            </Card>
          </div>
          <Notice tone="info"><ul className="list-disc pl-5">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice>
        </div>
      )}
    </>
  )
}
