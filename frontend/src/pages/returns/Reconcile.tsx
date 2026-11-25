import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { AgeBadge, StatusBadge } from '../../components/returns-parts'
import { channelLabel } from '../../components/returns-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'

interface Brief {
  id: string; number: string; tracking_code: string; order_number: string; order_channel: string; carrier: string; status: 'expected' | 'received' | 'inspecting' | 'inspected' | 'resolved' | 'closed' | 'cancelled'
  return_date: string; age_days: number; qty_expected: number; qty_physical: number; variance: number | null; qty_good: number; qty_damaged: number; qty_missing: number
}
interface Rec {
  overdue_days: number
  summary: {
    expected_cases: number; received_cases: number; receive_rate: number | null; waiting_cases: number; missing_cases: number; unexpected_cases: number; mismatch_cases: number
    expected_units: number; inspected_expected_units: number; inspected_physical_units: number; short_units: number; excess_units: number; damaged_units: number; damaged_rate: number | null; orders_without_case: number
  }
  missing: Brief[]; unexpected: Brief[]; mismatch: Brief[]
  orders_without_case: { channel: string; order_number: string; date: string; qty: number; status: string; codes: string[] }[]
  ageing_expected: { bucket: string; count: number }[]; ageing_uninspected: { bucket: string; count: number }[]; notes: string[]
}

function CaseLink({ c, to = 'inspection' }: { c: Brief; to?: string }) {
  return <Link className="font-medium text-brand-700 hover:underline" to={`/returns/${to}?case=${c.id}`}>{c.number}</Link>
}

function Bars({ data }: { data: { bucket: string; count: number }[] }) {
  const max = Math.max(1, ...data.map((d) => d.count))
  return (
    <ul className="space-y-1.5 text-sm">
      {data.map((d) => (
        <li key={d.bucket} className="flex items-center gap-2"><span className="w-16 text-ink-500">{d.bucket} ngày</span>
          <div className="h-3 flex-1 rounded bg-ink-100"><div className="h-3 rounded bg-brand-500" style={{ width: `${(d.count / max) * 100}%` }} /></div><span className="num w-8 text-right font-medium">{d.count}</span></li>
      ))}
    </ul>
  )
}

export default function ReturnsReconcile() {
  const { from, to } = usePeriod()
  const [overdue, setOverdue] = useState(7)
  const [cancelled, setCancelled] = useState(false)
  const q = useQuery({ queryKey: ['returns', 'reconcile', from, to, overdue, cancelled], queryFn: () => get<Rec>('/returns/reconcile', { date_from: from, date_to: to, overdue_days: overdue, include_cancelled_orders: cancelled }) })
  const d = q.data
  const s = d?.summary
  return (
    <>
      <PageHeader title="Đối soát giao hoàn" subtitle={`So sánh hàng hoàn dự kiến (file nhập / đơn đã hoàn) với kiện thực nhận tại kho trong kỳ ${fmtDate(from)} – ${fmtDate(to)}.`}
        actions={(
          <div className="flex items-end gap-3">
            <Field label="Quá hạn sau (ngày)"><input type="number" min={0} max={120} className="!w-24" value={overdue} onChange={(e) => setOverdue(Math.max(0, Math.min(120, Number(e.target.value) || 0)))} /></Field>
            <label className="mb-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={cancelled} onChange={(e) => setCancelled(e.target.checked)} />Tính cả đơn hủy</label>
          </div>
        )} />
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : d && s && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Hồ sơ dự kiến" value={fmtNum(s.expected_cases)} sub={`${fmtNum(s.expected_units)} sản phẩm`} />
            <Stat label="Đã về kho" value={fmtNum(s.received_cases)} sub={`Tỷ lệ về kho ${fmtPct(s.receive_rate)}`} tone="good" />
            <Stat label={`Chưa về > ${d.overdue_days} ngày`} value={fmtNum(s.missing_cases)} tone={s.missing_cases ? 'bad' : 'neutral'} sub={`${fmtNum(s.waiting_cases)} hồ sơ còn đang chờ`} />
            <Stat label="Nhận ngoài dự kiến" value={fmtNum(s.unexpected_cases)} tone={s.unexpected_cases ? 'bad' : 'neutral'} />
            <Stat label="Hồ sơ lệch số lượng" value={fmtNum(s.mismatch_cases)} sub={`Thiếu ${fmtNum(s.short_units)} · thừa ${fmtNum(s.excess_units)} sản phẩm`} tone={s.mismatch_cases ? 'bad' : 'neutral'} />
            <Stat label="Hàng hỏng khi kiểm" value={fmtNum(s.damaged_units)} sub={`${fmtPct(s.damaged_rate)} hàng thực nhận`} />
            <Stat label="Đơn hoàn chưa có hồ sơ" value={fmtNum(s.orders_without_case)} tone={s.orders_without_case ? 'bad' : 'neutral'} sub="Từ module Đơn hàng" />
          </div>

          <Card title={`Chưa về kho quá ${d.overdue_days} ngày (${d.missing.length})`} padded={false}>
            {!d.missing.length ? <div className="p-4 text-sm text-ink-500">Không có kiện nào quá hạn.</div> : (
              <Table head={[{ label: 'Hồ sơ' }, { label: 'Mã vận đơn / đơn' }, { label: 'Kênh' }, { label: 'ĐVVC' }, { label: 'Ngày hoàn' }, { label: 'Quá hạn' }, { label: 'SL dự kiến', right: true }]}>
                {d.missing.map((c) => <tr key={c.id}><Td><CaseLink c={c} to="aftercare" /></Td><Td><div className="num">{c.tracking_code || '—'}</div><div className="text-xs text-ink-500">{c.order_number}</div></Td><Td>{channelLabel(c.order_channel)}</Td><Td>{c.carrier || '—'}</Td><Td>{fmtDate(c.return_date)}</Td><Td><AgeBadge days={c.age_days} /></Td><Td right>{c.qty_expected}</Td></tr>)}
              </Table>
            )}
          </Card>

          <Card title={`Nhận ngoài dự kiến (${d.unexpected.length})`} padded={false}>
            {!d.unexpected.length ? <div className="p-4 text-sm text-ink-500">Mọi kiện đã nhận đều có hồ sơ dự kiến.</div> : (
              <Table head={[{ label: 'Hồ sơ' }, { label: 'Mã vận đơn' }, { label: 'ĐVVC' }, { label: 'Trạng thái' }, { label: 'Ngày nhận' }]}>
                {d.unexpected.map((c) => <tr key={c.id}><Td><CaseLink c={c} /></Td><Td className="num">{c.tracking_code}</Td><Td>{c.carrier || '—'}</Td><Td><StatusBadge status={c.status} /></Td><Td>{fmtDate(c.return_date)}</Td></tr>)}
              </Table>
            )}
          </Card>

          <Card title={`Lệch số lượng sau kiểm đếm (${d.mismatch.length})`} padded={false}>
            {!d.mismatch.length ? <div className="p-4 text-sm text-ink-500">Không có chênh lệch giữa dự kiến và thực nhận.</div> : (
              <Table head={[{ label: 'Hồ sơ' }, { label: 'Mã vận đơn / đơn' }, { label: 'Dự kiến', right: true }, { label: 'Thực nhận (tốt + hỏng)', right: true }, { label: 'Chênh lệch', right: true }, { label: 'Hỏng', right: true }, { label: 'Thiếu', right: true }]}>
                {d.mismatch.map((c) => <tr key={c.id}><Td><CaseLink c={c} to="aftercare" /></Td><Td><div className="num">{c.tracking_code || '—'}</div><div className="text-xs text-ink-500">{c.order_number}</div></Td><Td right>{c.qty_expected}</Td><Td right>{c.qty_physical}</Td>
                  <Td right className={(c.variance ?? 0) < 0 ? 'text-rose-600' : 'text-amber-700'}>{(c.variance ?? 0) > 0 ? `+${c.variance}` : c.variance}</Td><Td right>{c.qty_damaged}</Td><Td right>{c.qty_missing}</Td></tr>)}
              </Table>
            )}
          </Card>

          <Card title={`Đơn đã hoàn trong module Đơn hàng nhưng chưa có hồ sơ (${d.orders_without_case.length})`} padded={false}
            actions={d.orders_without_case.length > 0 && <Link className="text-sm font-medium text-brand-700 hover:underline" to="/returns/import">Tạo hồ sơ →</Link>}>
            {!d.orders_without_case.length ? <div className="p-4 text-sm text-ink-500">Mọi đơn hoàn trong kỳ đều đã có hồ sơ.</div> : (
              <Table head={[{ label: 'Mã đơn' }, { label: 'Kênh' }, { label: 'Ngày' }, { label: 'Mã SP' }, { label: 'SL', right: true }, { label: 'Trạng thái' }]}>
                {d.orders_without_case.map((o) => <tr key={`${o.channel}-${o.order_number}`}><Td className="num">{o.order_number}</Td><Td>{channelLabel(o.channel)}</Td><Td>{fmtDate(o.date)}</Td><Td>{o.codes.join(', ') || '—'}</Td><Td right>{o.qty}</Td><Td><Badge tone={o.status === 'cancelled' ? 'gray' : 'amber'}>{o.status === 'cancelled' ? 'Đã hủy' : 'Hoàn/trả'}</Badge></Td></tr>)}
              </Table>
            )}
          </Card>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Card title="Tuổi hồ sơ dự kiến chưa về (mọi kỳ)">{d.ageing_expected.every((b) => !b.count) ? <Empty>Không có hồ sơ chờ về.</Empty> : <Bars data={d.ageing_expected} />}</Card>
            <Card title="Tuổi kiện đã nhận chưa kiểm xong (mọi kỳ)">{d.ageing_uninspected.every((b) => !b.count) ? <Empty>Không có kiện chờ kiểm.</Empty> : <Bars data={d.ageing_uninspected} />}</Card>
          </div>
          <Notice tone="info"><ul className="list-disc pl-4">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice>
        </div>
      )}
    </>
  )
}
