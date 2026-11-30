import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import type { ReactNode } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { OfficeOnly } from '../../components/wms-ui'
import { CHANNEL_LABEL, downloadText, fmtAge, fmtDateTime, toCsv, type Bucket, type DashboardData, type DueGroup, type StatsData } from '../../components/wms-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'
import { SERIES, STATUS } from '../../lib/chart'

const C = { accepted: STATUS.good, duplicate: STATUS.warning, pending: STATUS.info, rejected: STATUS.bad, handed: STATUS.good, backlog: STATUS.warning, brand: SERIES[0] }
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
        <Bar dataKey="pending" name="Chờ đối soát" stackId="a" fill={C.pending} />
        <Bar dataKey="rejected" name="Lỗi / ngoại lệ" stackId="a" fill={C.rejected} />
      </BarChart>
    </ResponsiveContainer>
  )
}

function BucketTable({ rows, label }: { rows: ({ name: string } & Bucket)[]; label: string }) {
  if (!rows.length) return null
  return (
    <Table head={[{ label }, { label: 'Đã quét', right: true }, { label: 'Trùng', right: true }, { label: 'Chờ đối soát', right: true }, { label: 'Lỗi', right: true }, { label: 'Tổng lượt', right: true }]}>
      {rows.map((r) => <tr key={r.name}><Td>{r.name}</Td><Td right>{fmtNum(r.accepted)}</Td><Td right>{fmtNum(r.duplicate)}</Td><Td right>{fmtNum(r.pending)}</Td><Td right>{fmtNum(r.rejected)}</Td><Td right>{fmtNum(r.total)}</Td></tr>)}
    </Table>
  )
}

const rate = (v: number | null) => (v == null ? 'Chưa đủ dữ liệu' : fmtPct(v))

function GroupTable({ rows, label, name }: { rows: DueGroup[]; label: string; name: (n: string) => string }) {
  if (!rows.length) return <Empty>Chưa có dữ liệu.</Empty>
  return (
    <Table head={[{ label }, { label: 'Cần xuất', right: true }, { label: 'Đã tít', right: true }, { label: 'Chưa tít', right: true }, { label: 'Đã bàn giao', right: true }, { label: 'Tỷ lệ tít', right: true }, { label: 'Ngoại lệ', right: true }]}>
      {rows.map((r) => <tr key={r.name}><Td>{name(r.name)}</Td><Td right>{fmtNum(r.eligible)}</Td><Td right>{fmtNum(r.scanned)}</Td><Td right>{fmtNum(r.unscanned)}</Td><Td right>{fmtNum(r.handed)}</Td><Td right>{r.scan_rate == null ? '—' : fmtPct(r.scan_rate)}</Td><Td right>{fmtNum(r.exceptions)}</Td></tr>)}
    </Table>
  )
}

/** Outbound progress of the parcels that must ship in the period, with scan productivity of the same days. */
function DueBoard({ from, to }: { from: string; to: string }) {
  const q = useQuery({ queryKey: ['wms', 'dashboard', from, to], queryFn: () => get<DashboardData>('/wms/dashboard', { date_from: from, date_to: to }), refetchInterval: 30_000 })
  const d = q.data
  const hours = (d?.hours ?? []).filter((_, i, all) => all.slice(0, i + 1).some((x) => x.scanned) && all.slice(i).some((x) => x.scanned))
  return (
    <section aria-label="Tiến độ theo ngày cần xuất" className="mb-4 space-y-4">
      <h2 className="text-base font-semibold">Tiến độ xuất kho theo ngày cần xuất</h2>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat label="Vận đơn cần xuất" value={fmtNum(d.totals.eligible)} sub={`${fmtNum(d.totals.exceptions)} ngoại lệ không tính`} />
            <Stat label="Đã tít thành công" value={fmtNum(d.totals.scanned)} sub={`Tiến độ quét: ${rate(d.totals.scan_rate)}`} tone="good" />
            <Stat label="Chưa tít" value={fmtNum(d.totals.unscanned)} tone={d.totals.unscanned ? 'bad' : 'neutral'} />
            <Stat label="Đã bàn giao" value={fmtNum(d.totals.handed)} sub={`${rate(d.totals.handover_rate)} · ${fmtNum(d.totals.waiting)} chờ bàn giao`} />
            <Stat label="Lượt trùng / chờ / lỗi" value={`${fmtNum(d.attempts.duplicate)} / ${fmtNum(d.attempts.pending)} / ${fmtNum(d.attempts.error)}`} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Theo sàn / kênh" padded={false}><div className="p-4"><GroupTable rows={d.channels} label="Kênh" name={(n) => CHANNEL_LABEL[n] ?? (n || 'Chưa rõ')} /></div></Card>
            <Card title="Theo hãng vận chuyển" padded={false}><div className="p-4"><GroupTable rows={d.carriers} label="ĐVVC" name={(n) => n || 'Chưa rõ'} /></div></Card>
            <Card title="Năng suất nhân viên" padded={false}>
              <div className="p-4">{d.staff.length ? (
                <Table head={[{ label: 'Nhân viên' }, { label: 'Thành công', right: true }, { label: 'Trùng', right: true }, { label: 'Chờ', right: true }, { label: 'Lỗi', right: true }, { label: 'Lượt đầu' }, { label: 'Lượt cuối' }]}>
                  {d.staff.map((r) => <tr key={r.name}><Td>{r.name}</Td><Td right>{fmtNum(r.success)}</Td><Td right>{fmtNum(r.duplicate)}</Td><Td right>{fmtNum(r.pending)}</Td><Td right>{fmtNum(r.error)}</Td><Td className="num whitespace-nowrap">{fmtDateTime(r.first)}</Td><Td className="num whitespace-nowrap">{fmtDateTime(r.last)}</Td></tr>)}
                </Table>
              ) : <Empty>Chưa có lượt quét trong kỳ.</Empty>}</div>
            </Card>
            <Chart title="Quét thành công theo giờ" empty={hours.length === 0}>
              <ResponsiveContainer>
                <BarChart data={hours}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="hour" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} /><Tooltip /><Bar dataKey="scanned" name="Đã tít" fill={C.brand} /></BarChart>
              </ResponsiveContainer>
            </Chart>
          </div>
        </>
      )}
    </section>
  )
}

export default function WmsReports() {
  return <OfficeOnly><ReportsPage /></OfficeOnly>
}

function ReportsPage() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['wms', 'stats', from, to], queryFn: () => get<StatsData>('/wms/stats', { date_from: from, date_to: to }) })
  const d = q.data
  const none = !d || d.totals.total === 0
  const perDay = (d?.per_day ?? []).map((x) => ({ ...x, label: shortDay(x.date), dupRate: x.total ? Math.round((x.duplicate / x.total) * 1000) / 10 : 0 }))

  function exportCsv() {
    if (!d) return
    downloadText(`bao-cao-kho_${from}_${to}.csv`, toCsv([
      ['Ngày', 'Đã quét', 'Trùng', 'Chờ đối soát', 'Lỗi', 'Tổng lượt'],
      ...d.per_day.map((x) => [x.date, x.accepted, x.duplicate, x.pending, x.rejected, x.total]),
      [], ['Nhân viên', 'Đã quét', 'Trùng', 'Chờ đối soát', 'Lỗi', 'Tổng lượt'], ...d.per_staff.map((x) => [x.name, x.accepted, x.duplicate, x.pending, x.rejected, x.total]),
      [], ['Ca', 'Đã quét', 'Trùng', 'Chờ đối soát', 'Lỗi', 'Tổng lượt'], ...d.per_shift.map((x) => [x.name, x.accepted, x.duplicate, x.pending, x.rejected, x.total]),
      [], ['ĐVVC', 'Đã quét', 'Đã bàn giao', 'Tồn'], ...d.per_carrier.map((x) => [x.name, x.scanned, x.handed_over, x.backlog]),
      [], ['Kho', 'Đã quét', 'Trùng', 'Chờ đối soát', 'Lỗi', 'Tổng lượt'], ...d.per_warehouse.map((x) => [x.name, x.accepted, x.duplicate, x.pending, x.rejected, x.total]),
    ]))
  }

  return (
    <>
      <PageHeader title="Báo cáo & thống kê" subtitle={`Kỳ ${fmtDate(from)} – ${fmtDate(to)} (giờ Việt Nam).`}
        actions={<Button variant="secondary" onClick={exportCsv} disabled={!d}><Download className="h-4 w-4" />Xuất CSV</Button>} />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      <DueBoard from={from} to={to} />
      {d && (
        <div className="space-y-4">
          <h2 className="pt-2 text-base font-semibold">Lượt quét trong kỳ</h2>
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
                  <Bar dataKey="pending" name="Chờ đối soát" stackId="a" fill={C.pending} />
                  <Bar dataKey="rejected" name="Lỗi / ngoại lệ" stackId="a" fill={C.rejected} />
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
