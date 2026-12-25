import { FlowHeader } from '../../components/returns-flow'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { V25Report } from '../../components/returns-v25-report'
import { Card, ErrorBox, Notice, Spinner, Stat, Table, Td } from '../../components/ui'
import { OfficeOnly } from '../../components/returns-parts'
import { channelLabel, SIDE_NAME } from '../../components/returns-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct, fmtVnd } from '../../lib/format'
import { SERIES } from '../../lib/chart'

interface Rate { name: string; returned_units: number; units_sold: number | null; return_rate: number | null; cases?: number; lines?: number; lost_units?: number; restocked_units?: number }
interface Operations {
  totals: Record<string, number>
  carriers: { carrier: string; filter: string; total: number; required: number; received: number; needs_check: number; in_transit: number; overdue: number; claims: number; check_value: number }[]
  states: { state: string; label: string; count: number }[]
  waiting_receipts: number
}

// card -> aftercare list filter
const CARDS: [string, string, string, boolean][] = [
  ['total', 'Tổng yêu cầu', '', false], ['required', 'Cần nhận hàng', 'required', false], ['received', 'Đã nhận hoàn kho', 'received', false],
  ['needs_check', 'Chưa nhận – cần kiểm tra', 'needs_check', true], ['in_transit', 'Đang trung chuyển', 'primary:in_transit', false],
  ['overdue', 'Quá ngày dự kiến', 'overdue', true], ['waiting_inspection', 'Đã nhận, chờ kiểm', 'waiting_inspection', false],
  ['received_full', 'Nhận đủ nguyên vẹn', 'received_full', false], ['received_short', 'Nhận thiếu', 'received_short', true],
  ['goods_problem', 'Hàng có vấn đề', 'goods_problem', true], ['claims', 'Đang khiếu nại', 'claims', false],
  ['refund_only', 'Chỉ hoàn tiền', 'refund_only', false], ['refund_missing', 'Đã hoàn tiền, chưa thấy hàng', 'refund_missing', true],
  ['verify', 'Cần xác minh dữ liệu', 'primary:verify', false], ['cancelled', 'Đơn hủy', 'cancelled', false], ['not_required', 'Không cần hoàn kho', 'not_required', false],
]

/** Operational picture of return cases by the date the request was raised (reference KPIs). */
function OperationsBoard({ from, to }: { from: string; to: string }) {
  const q = useQuery({ queryKey: ['returns', 'operations', from, to], queryFn: () => get<Operations>('/returns/reports/operations', { date_from: from, date_to: to, date_type: 'requested' }) })
  const d = q.data
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorBox error={q.error} onRetry={() => q.refetch()} />
  if (!d) return null
  const t = d.totals
  return (
    <section aria-label="Tình trạng hồ sơ hoàn" className="mb-6 space-y-4">
      <h2 className="text-base font-semibold">Tình trạng hồ sơ phát sinh trong kỳ</h2>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {CARDS.map(([key, label, state, bad]) => (
          <Link key={key} to={state ? `/returns/cases?state=${encodeURIComponent(state)}` : '/returns/cases'} className="block">
            <Stat label={label} value={fmtNum(t[key] ?? 0)} tone={bad && t[key] ? 'bad' : 'neutral'} />
          </Link>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Giá trị hàng chưa nhận cần kiểm" value={fmtVnd(t.check_value)} sub={t.unknown_check_value ? `${fmtNum(t.unknown_check_value)} hồ sơ chưa có giá trị` : undefined} />
        <Stat label="Giá trị hàng có vấn đề" value={fmtVnd(t.problem_value)} sub={t.unknown_problem_value ? `${fmtNum(t.unknown_problem_value)} hồ sơ chưa có giá trị` : undefined} />
        <Stat label="Bồi thường đã thực nhận" value={fmtVnd(t.compensation)} />
        <Link to="/returns/reconcile?tab=ledger" className="block"><Stat label="Kiện đã về chờ đối chiếu (hiện tại)" value={fmtNum(d.waiting_receipts)} tone={d.waiting_receipts ? 'bad' : 'neutral'} /></Link>
      </div>
      <Card title="Theo đơn vị vận chuyển" padded={false}>
        {d.carriers.length === 0 ? <div className="p-4 text-sm text-ink-500">Chưa có hồ sơ trong kỳ.</div> : (
          <Table head={[{ label: 'ĐVVC' }, { label: 'Hồ sơ', right: true }, { label: 'Cần nhận', right: true }, { label: 'Đã nhận', right: true }, { label: 'Cần kiểm tra', right: true }, { label: 'Trung chuyển', right: true }, { label: 'Quá hạn', right: true }, { label: 'Khiếu nại', right: true }, { label: 'Giá trị cần kiểm', right: true }]}>
            {d.carriers.map((r) => <tr key={r.carrier}><Td>{r.carrier}</Td><Td right>{fmtNum(r.total)}</Td><Td right>{fmtNum(r.required)}</Td><Td right>{fmtNum(r.received)}</Td><Td right className={r.needs_check ? 'font-semibold text-rose-600' : ''}>{fmtNum(r.needs_check)}</Td><Td right>{fmtNum(r.in_transit)}</Td><Td right>{fmtNum(r.overdue)}</Td><Td right>{fmtNum(r.claims)}</Td><Td right>{fmtVnd(r.check_value)}</Td></tr>)}
          </Table>
        )}
      </Card>
    </section>
  )
}

interface Overview {
  totals: {
    cases: number; excluded_no_goods: number; returned_units: number; units_sold: number; return_rate: number | null; inspected_physical_units: number; good_units: number; damaged_units: number; missing_units: number
    restocked_units: number; recovery_rate: number | null; value_lost_estimate: number; value_recovered_estimate: number; claim_paid: number; net_value_lost_estimate: number
    claim_open_value: number; claims: number; lines_without_cost: number
    return_rate_basis?: 'denominator' | 'sales'; denominator_missing?: boolean; denominator_orders?: number | null; return_orders?: number | null
  }
  by_channel: Rate[]; by_product: Rate[]
  by_reason: { name: string; side: string | null; returned_units: number; cases: number; share: number | null; return_rate: number | null }[]
  by_carrier: { name: string; returned_units: number; cases: number; lost_units: number; claims: number; share: number | null }[]
  by_week: { week: string; returned_units: number; units_sold: number; return_rate: number | null }[]
  by_condition: { name: string; units: number }[]; notes: string[]
}

const tone = (r: number | null): 'good' | 'bad' | 'neutral' => (r == null ? 'neutral' : r > 0.15 ? 'bad' : r < 0.05 ? 'good' : 'neutral')

export default function ReturnsOverview() {
  return (
    <>
      <FlowHeader title="Hiểu nguyên nhân. Giảm hoàn và hủy." subtitle="Tình trạng hồ sơ hoàn và tỷ lệ hoàn theo kỳ đang chọn." />
      <OfficeOnly><OverviewBody /></OfficeOnly>
    </>
  )
}

function OverviewBody() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['returns', 'overview', from, to], queryFn: () => get<Overview>('/returns/reports/overview', { date_from: from, date_to: to }) })
  const d = q.data
  const t = d?.totals
  const weekly = d?.by_week.map((w) => ({ ...w, label: fmtDate(w.week).slice(0, 5), pct: w.return_rate == null ? null : +(w.return_rate * 100).toFixed(2) })) ?? []
  const reasons = d?.by_reason.slice(0, 8).map((r) => ({ name: r.name, units: r.returned_units })) ?? []
  return (
    <>
      <OperationsBoard from={from} to={to} />
      <div className="mb-6"><V25Report from={from} to={to} /></div>
      <h2 className="mb-3 text-base font-semibold">Tỷ lệ hoàn kỳ {fmtDate(from)} – {fmtDate(to)} (số đơn hoàn ÷ mẫu số nhập tay; nếu chưa nhập thì tạm chia cho số bán trong ERP; tiền thiệt hại ước tính theo giá vốn)</h2>
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : d && t && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Tỷ lệ hoàn" info={t.return_rate_basis === 'denominator' ? 'Số đơn hoàn chia tổng đơn bán bạn đã nhập tay cho đúng kỳ.' : 'Chưa có mẫu số nhập tay nên đang chia cho số lượng bán trong ERP. Số này có thể lệch nhiều so với thực tế.'} value={t.return_rate == null ? '—' : fmtPct(t.return_rate)} tone={t.denominator_missing ? 'neutral' : tone(t.return_rate)}
              sub={t.return_rate_basis === 'denominator' ? `${fmtNum(t.return_orders ?? 0)} đơn hoàn / ${fmtNum(t.denominator_orders ?? 0)} đơn bán (nhập tay)` : t.return_rate == null ? 'Chưa có số lượng bán trong kỳ' : `Chưa có mẫu số nhập tay · ${fmtNum(t.returned_units)} hoàn / ${fmtNum(t.units_sold)} bán trong ERP`} />
            <Stat label="Số lượng hoàn" value={fmtNum(t.returned_units)} sub={`${fmtNum(t.cases)} hồ sơ`} />
            <Stat label="Tỷ lệ thu hồi nhập kho" info="Số lượng nhập lại kho chia số lượng đã kiểm thực tế." value={t.recovery_rate == null ? '—' : fmtPct(t.recovery_rate)} tone="good" sub={`${fmtNum(t.restocked_units)} / ${fmtNum(t.inspected_physical_units)} đã kiểm`} />
            <Stat label="Thiệt hại (ước tính)" info="Giá trị theo giá vốn của hàng hỏng và hàng thiếu. Là số ước tính." value={fmtVnd(t.value_lost_estimate)} tone={t.value_lost_estimate ? 'bad' : 'neutral'} sub={`${fmtNum(t.damaged_units)} hỏng + ${fmtNum(t.missing_units)} thiếu · sau bồi thường ${fmtVnd(t.net_value_lost_estimate)}`} />
            <Stat label="Giá trị thu hồi (ước tính)" value={fmtVnd(t.value_recovered_estimate)} sub="Hàng đã nhập lại kho × giá vốn" />
            <Stat label="Khiếu nại ĐVVC đang mở" value={fmtVnd(t.claim_open_value)} sub={`${fmtNum(t.claims)} khiếu nại trong kỳ · đã bồi thường ${fmtVnd(t.claim_paid)}`} />
          </div>
          {t.lines_without_cost > 0 && <Notice tone="warning">{t.lines_without_cost} dòng hàng chưa có giá vốn trong Tài chính nên chưa được tính vào giá trị ước tính.</Notice>}

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card title="Tỷ lệ hoàn theo tuần (%)">
              {!weekly.length ? <div className="p-4 text-sm text-ink-500">Chưa có dữ liệu trong kỳ.</div> : (
                <div className="h-64"><ResponsiveContainer><LineChart data={weekly}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="label" fontSize={11} /><YAxis fontSize={11} unit="%" />
                  <Tooltip formatter={(v) => (v == null ? '—' : `${v}%`)} labelFormatter={(l) => `Tuần từ ${l}`} /><Line type="monotone" dataKey="pct" name="Tỷ lệ hoàn" stroke={SERIES[0]} strokeWidth={2} dot connectNulls /></LineChart></ResponsiveContainer></div>
              )}
              <Table className="mt-3" head={[{ label: 'Tuần từ' }, { label: 'Hoàn', right: true }, { label: 'Bán', right: true }, { label: 'Tỷ lệ', right: true }]}>
                {d.by_week.map((w) => <tr key={w.week}><Td>{fmtDate(w.week)}</Td><Td right>{fmtNum(w.returned_units)}</Td><Td right>{fmtNum(w.units_sold)}</Td><Td right>{w.return_rate == null ? '—' : fmtPct(w.return_rate)}</Td></tr>)}
              </Table>
            </Card>
            <Card title="Hoàn theo lý do (số lượng)">
              {!reasons.length ? <div className="p-4 text-sm text-ink-500">Chưa có dữ liệu trong kỳ.</div> : (
                <div className="h-64"><ResponsiveContainer><BarChart data={reasons} layout="vertical" margin={{ left: 30 }}><CartesianGrid strokeDasharray="3 3" horizontal={false} /><XAxis type="number" fontSize={11} allowDecimals={false} /><YAxis type="category" dataKey="name" width={140} fontSize={11} />
                  <Tooltip /><Bar dataKey="units" name="Số lượng" fill={SERIES[0]} radius={[0, 4, 4, 0]} /></BarChart></ResponsiveContainer></div>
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
