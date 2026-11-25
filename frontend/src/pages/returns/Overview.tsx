import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Badge, Card, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { channelLabel, SIDE_NAME, type Summary } from '../../components/returns-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct, fmtVnd } from '../../lib/format'

interface Rate { name: string; returned_units: number; units_sold: number | null; return_rate: number | null; cases?: number; lines?: number; lost_units?: number; restocked_units?: number }
interface Overview {
  totals: {
    cases: number; returned_units: number; units_sold: number; return_rate: number | null; inspected_physical_units: number; good_units: number; damaged_units: number; missing_units: number
    restocked_units: number; recovery_rate: number | null; value_lost_estimate: number; value_recovered_estimate: number; claim_paid: number; net_value_lost_estimate: number
    claim_open_value: number; claims: number; lines_without_cost: number
  }
  by_channel: Rate[]; by_product: Rate[]
  by_reason: { name: string; side: string | null; returned_units: number; cases: number; share: number | null; return_rate: number | null }[]
  by_carrier: { name: string; returned_units: number; cases: number; lost_units: number; claims: number; share: number | null }[]
  by_week: { week: string; returned_units: number; units_sold: number; return_rate: number | null }[]
  by_condition: { name: string; units: number }[]; notes: string[]
}

const tone = (r: number | null): 'good' | 'bad' | 'neutral' => (r == null ? 'neutral' : r > 0.15 ? 'bad' : r < 0.05 ? 'good' : 'neutral')

export default function ReturnsOverview() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['returns', 'overview', from, to], queryFn: () => get<Overview>('/returns/reports/overview', { date_from: from, date_to: to }) })
  const sm = useQuery({ queryKey: ['returns', 'summary'], queryFn: () => get<Summary>('/returns/summary') })
  const d = q.data
  const t = d?.totals
  const weekly = d?.by_week.map((w) => ({ ...w, label: fmtDate(w.week).slice(0, 5), pct: w.return_rate == null ? null : +(w.return_rate * 100).toFixed(2) })) ?? []
  const reasons = d?.by_reason.slice(0, 8).map((r) => ({ name: r.name, units: r.returned_units })) ?? []
  return (
    <>
      <PageHeader title="Báo cáo & tỷ lệ hoàn" subtitle={`Kỳ ${fmtDate(from)} – ${fmtDate(to)}. Tỷ lệ hoàn = số lượng hoàn ÷ số lượng bán cùng kỳ; tiền thiệt hại là ước tính theo giá vốn.`} />
      {sm.data && (
        <div className="mb-4 flex flex-wrap gap-2 text-sm">
          <Link to="/returns/receiving"><Badge tone="amber">{sm.data.uninspected} kiện chờ kiểm</Badge></Link>
          <Link to="/returns/aftercare"><Badge tone="brand">{sm.data.awaiting_decision} hồ sơ chờ quyết định</Badge></Link>
          <Link to="/returns/reconcile"><Badge tone="gray">{sm.data.counts.expected} kiện dự kiến chưa về</Badge></Link>
          <Link to="/returns/aftercare"><Badge tone={sm.data.open_claims_value ? 'amber' : 'gray'}>Khiếu nại đang mở {fmtVnd(sm.data.open_claims_value)}</Badge></Link>
        </div>
      )}
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : d && t && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Tỷ lệ hoàn" value={t.return_rate == null ? '—' : fmtPct(t.return_rate)} tone={tone(t.return_rate)} sub={t.return_rate == null ? 'Chưa có số lượng bán trong kỳ' : `${fmtNum(t.returned_units)} hoàn / ${fmtNum(t.units_sold)} bán`} />
            <Stat label="Số lượng hoàn" value={fmtNum(t.returned_units)} sub={`${fmtNum(t.cases)} hồ sơ`} />
            <Stat label="Tỷ lệ thu hồi nhập kho" value={t.recovery_rate == null ? '—' : fmtPct(t.recovery_rate)} tone="good" sub={`${fmtNum(t.restocked_units)} / ${fmtNum(t.inspected_physical_units)} đã kiểm`} />
            <Stat label="Thiệt hại (ước tính)" value={fmtVnd(t.value_lost_estimate)} tone={t.value_lost_estimate ? 'bad' : 'neutral'} sub={`${fmtNum(t.damaged_units)} hỏng + ${fmtNum(t.missing_units)} thiếu · sau bồi thường ${fmtVnd(t.net_value_lost_estimate)}`} />
            <Stat label="Giá trị thu hồi (ước tính)" value={fmtVnd(t.value_recovered_estimate)} sub="Hàng đã nhập lại kho × giá vốn" />
            <Stat label="Khiếu nại ĐVVC đang mở" value={fmtVnd(t.claim_open_value)} sub={`${fmtNum(t.claims)} khiếu nại trong kỳ · đã bồi thường ${fmtVnd(t.claim_paid)}`} />
          </div>
          {t.lines_without_cost > 0 && <Notice tone="warning">{t.lines_without_cost} dòng hàng chưa có giá vốn trong Tài chính nên chưa được tính vào giá trị ước tính.</Notice>}

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card title="Tỷ lệ hoàn theo tuần (%)">
              {!weekly.length ? <div className="p-4 text-sm text-ink-500">Chưa có dữ liệu trong kỳ.</div> : (
                <div className="h-64"><ResponsiveContainer><LineChart data={weekly}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="label" fontSize={11} /><YAxis fontSize={11} unit="%" />
                  <Tooltip formatter={(v) => (v == null ? '—' : `${v}%`)} labelFormatter={(l) => `Tuần từ ${l}`} /><Line type="monotone" dataKey="pct" name="Tỷ lệ hoàn" stroke="#eb690b" strokeWidth={2} dot connectNulls /></LineChart></ResponsiveContainer></div>
              )}
              <Table className="mt-3" head={[{ label: 'Tuần từ' }, { label: 'Hoàn', right: true }, { label: 'Bán', right: true }, { label: 'Tỷ lệ', right: true }]}>
                {d.by_week.map((w) => <tr key={w.week}><Td>{fmtDate(w.week)}</Td><Td right>{fmtNum(w.returned_units)}</Td><Td right>{fmtNum(w.units_sold)}</Td><Td right>{w.return_rate == null ? '—' : fmtPct(w.return_rate)}</Td></tr>)}
              </Table>
            </Card>
            <Card title="Hoàn theo lý do (số lượng)">
              {!reasons.length ? <div className="p-4 text-sm text-ink-500">Chưa có dữ liệu trong kỳ.</div> : (
                <div className="h-64"><ResponsiveContainer><BarChart data={reasons} layout="vertical" margin={{ left: 30 }}><CartesianGrid strokeDasharray="3 3" horizontal={false} /><XAxis type="number" fontSize={11} allowDecimals={false} /><YAxis type="category" dataKey="name" width={140} fontSize={11} />
                  <Tooltip /><Bar dataKey="units" name="Số lượng" fill="#eb690b" radius={[0, 4, 4, 0]} /></BarChart></ResponsiveContainer></div>
              )}
              <Table className="mt-3" head={[{ label: 'Lý do' }, { label: 'Bên' }, { label: 'SL', right: true }, { label: 'Tỷ trọng', right: true }]}>
                {d.by_reason.map((r) => <tr key={r.name}><Td>{r.name}</Td><Td>{r.side ? SIDE_NAME[r.side] : '—'}</Td><Td right>{fmtNum(r.returned_units)}</Td><Td right>{fmtPct(r.share)}</Td></tr>)}
              </Table>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card title="Theo kênh bán" padded={false}>
              <Table head={[{ label: 'Kênh' }, { label: 'Hoàn', right: true }, { label: 'Bán', right: true }, { label: 'Tỷ lệ hoàn', right: true }]}>
                {d.by_channel.map((r) => <tr key={r.name}><Td>{channelLabel(r.name)}</Td><Td right>{fmtNum(r.returned_units)}</Td><Td right>{r.units_sold == null ? '—' : fmtNum(r.units_sold)}</Td><Td right>{r.return_rate == null ? '—' : fmtPct(r.return_rate)}</Td></tr>)}
              </Table>
              {!d.by_channel.length && <div className="p-4 text-sm text-ink-500">Chưa có dữ liệu.</div>}
            </Card>
            <Card title="Theo đơn vị vận chuyển" padded={false}>
              <Table head={[{ label: 'ĐVVC' }, { label: 'Hồ sơ', right: true }, { label: 'SL hoàn', right: true }, { label: 'Hỏng/thiếu', right: true }, { label: 'Khiếu nại', right: true }]}>
                {d.by_carrier.map((r) => <tr key={r.name}><Td>{r.name}</Td><Td right>{fmtNum(r.cases)}</Td><Td right>{fmtNum(r.returned_units)}</Td><Td right>{fmtNum(r.lost_units)}</Td><Td right>{fmtNum(r.claims)}</Td></tr>)}
              </Table>
              {!d.by_carrier.length && <div className="p-4 text-sm text-ink-500">Chưa có dữ liệu.</div>}
            </Card>
          </div>

          <Card title="Theo mã sản phẩm (tối đa 100 mã, nhiều nhất trước)" padded={false}>
            <Table head={[{ label: 'Mã sản phẩm' }, { label: 'Hoàn', right: true }, { label: 'Bán', right: true }, { label: 'Tỷ lệ hoàn', right: true }, { label: 'Hỏng/thiếu', right: true }, { label: 'Đã nhập lại kho', right: true }]}>
              {d.by_product.map((r) => <tr key={r.name}><Td className="font-medium">{r.name}</Td><Td right>{fmtNum(r.returned_units)}</Td><Td right>{r.units_sold == null ? '—' : fmtNum(r.units_sold)}</Td>
                <Td right className={r.return_rate != null && r.return_rate > 0.15 ? 'font-semibold text-rose-600' : ''}>{r.return_rate == null ? '—' : fmtPct(r.return_rate)}</Td><Td right>{fmtNum(r.lost_units)}</Td><Td right>{fmtNum(r.restocked_units)}</Td></tr>)}
            </Table>
            {!d.by_product.length && <div className="p-4 text-sm text-ink-500">Chưa có dữ liệu.</div>}
          </Card>
          <Notice tone="info"><ul className="list-disc pl-4">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice>
        </div>
      )}
    </>
  )
}
