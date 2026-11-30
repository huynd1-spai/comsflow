// Quick report of goods received: matched to an order vs. not yet matched, per code / colour / size and per day.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { SIZES } from './production-model'
import { Bars, ExportButtons, addDays, today } from './production-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, Spinner, Stat, Table, Td, Copyable } from './ui'
import { MUTED, SERIES } from '../lib/chart'
import { useKept } from '../lib/kept'

interface Entry { id: string; date: string; supplier: string; sku: string; color: string; size: string; qty: number; classification: 'matched' | 'unmatched'; order_id: string | null; code: string; bag: string; actor: string; note: string; reason: string }
interface Debt { order_id: string; code: string; supplier: string; delivery: string | null; sku: string; color: string; size: string; placed: number; received: number; pending: number; overdue: boolean }
interface Report {
  totals: { received: number; matched: number; unmatched: number; unmatched_percent: number; products: number; matched_receipts: number; unmatched_slips: number; pending: number; pending_orders: number; overdue_orders: number }
  products: { sku: string; qty: number; matched: number; unmatched: number; share: number; colors: { color: string; sizes: Record<string, number>; qty: number; matched: number; unmatched: number }[] }[]
  daily: { date: string; matched: number; unmatched: number }[]; entries: Entry[]; entry_count: number; debt: Debt[]; debt_count: number
  options: { skus: string[]; suppliers: string[] }
}

export function ReceivingReport() {
  const [f, setF] = useKept('ReceivingReport.f', () => ({ date_from: addDays(today(), -29), date_to: today(), sku: '', size: '', supplier: '', classification: 'all', search: '' }))
  const [limit, setLimit] = useState(100)
  const q = useQuery({ queryKey: ['production', 'receiving-report', f, limit], queryFn: () => get<Report>('/production/incoming-report', { ...f, limit }), placeholderData: keepPreviousData })
  const d = q.data
  return (
    <div className="space-y-4">
      <Card title="Báo cáo nhanh hàng về" actions={<ExportButtons kind="receiving" query={f} />}>
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-4">
          <Field label="Nhận từ ngày"><input type="date" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} /></Field>
          <Field label="Đến ngày"><input type="date" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} /></Field>
          <Field label="Mã"><select value={f.sku} onChange={(e) => setF({ ...f, sku: e.target.value })}><option value="">Tất cả</option>{d?.options.skus.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Size"><select value={f.size} onChange={(e) => setF({ ...f, size: e.target.value })}><option value="">Tất cả</option>{SIZES.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Xưởng"><select value={f.supplier} onChange={(e) => setF({ ...f, supplier: e.target.value })}><option value="">Tất cả</option>{d?.options.suppliers.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Phân loại"><select value={f.classification} onChange={(e) => setF({ ...f, classification: e.target.value })}><option value="all">Tất cả</option><option value="matched">Đã đối chiếu lệnh</option><option value="unmatched">Chưa đối chiếu lệnh</option></select></Field>
          <Field label="Tìm (không cần dấu)" className="sm:col-span-2"><input type="search" value={f.search} onChange={(e) => setF({ ...f, search: e.target.value })} /></Field>
        </div>
      </Card>
      <ErrorBox error={q.error} />
      {q.isLoading && <Spinner />}
      {d && (
        <>
          <section className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label="Tổng hợp hàng về">
            <Stat label="Tổng thực nhận" value={fmtNum(d.totals.received)} sub={`${d.totals.products} mã`} />
            <Stat label="Đã đối chiếu lệnh" value={fmtNum(d.totals.matched)} sub={`${d.totals.matched_receipts} biên nhận`} />
            <Stat label="Chưa đối chiếu lệnh" value={fmtNum(d.totals.unmatched)} sub={`${d.totals.unmatched_percent.toFixed(1).replace('.', ',')}% · ${d.totals.unmatched_slips} phiếu`} tone={d.totals.unmatched ? 'bad' : 'neutral'} />
            <Stat label="Còn thiếu hiện tại" value={fmtNum(d.totals.pending)} sub={`${d.totals.pending_orders} lệnh · ${d.totals.overdue_orders} quá hạn`} />
          </section>
          {d.totals.received === 0 ? <Empty>Chưa có hàng về trong bộ lọc này.</Empty> : (
            <>
              <div className="grid gap-4 lg:grid-cols-2">
                <Card title="Tỷ trọng sản lượng nhận theo mã"><Bars rows={d.products.slice(0, 8).map((p) => ({ key: p.sku, label: p.sku, value: p.qty, share: p.share }))} picked={f.sku} onPick={(k) => setF({ ...f, sku: f.sku === k ? '' : k })} /></Card>
                <Card title="Sản lượng nhận theo ngày"><div className="h-64"><ResponsiveContainer><BarChart data={d.daily.map((x) => ({ ...x, label: x.date.slice(5) }))}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="label" /><YAxis /><Tooltip /><Legend /><Bar dataKey="matched" name="Đã đối chiếu" stackId="a" fill={SERIES[0]} /><Bar dataKey="unmatched" name="Chưa đối chiếu" stackId="a" fill={MUTED} /></BarChart></ResponsiveContainer></div></Card>
              </div>
              <Card title="Mã → màu → số lượng từng size đã nhận" padded={false}>
                {d.products.map((p) => (
                  <details key={p.sku} className="border-b border-ink-100 px-4 py-2"><summary className="cursor-pointer text-sm"><b>{p.sku}</b> · {fmtNum(p.qty)} (đối chiếu {fmtNum(p.matched)} · chưa {fmtNum(p.unmatched)})</summary>
                    <Table head={[{ label: 'Màu' }, ...SIZES.map((s) => ({ label: s, right: true })), { label: 'Đã đối chiếu', right: true }, { label: 'Chưa', right: true }, { label: 'Tổng', right: true }]}>
                      {p.colors.map((c) => <tr key={c.color}><Td>{c.color}</Td>{SIZES.map((s) => <Td key={s} right>{fmtNum(c.sizes[s])}</Td>)}<Td right>{fmtNum(c.matched)}</Td><Td right>{fmtNum(c.unmatched)}</Td><Td right className="font-semibold">{fmtNum(c.qty)}</Td></tr>)}
                    </Table>
                  </details>
                ))}
              </Card>
              <Card title={`Chi tiết các đợt nhận (${d.entry_count} dòng)`} padded={false}>
                <Table head={[{ label: 'Ngày' }, { label: 'Phân loại' }, { label: 'Mã · màu · size' }, { label: 'SL', right: true }, { label: 'Xưởng' }, { label: 'Lệnh / bao' }, { label: 'Người ghi' }, { label: 'Ghi chú / lý do' }]}>
                  {d.entries.map((e) => <tr key={e.id}><Td>{fmtDate(e.date)}</Td><Td><Badge tone={e.classification === 'matched' ? 'green' : 'amber'}>{e.classification === 'matched' ? 'Đã đối chiếu' : 'Chưa đối chiếu'}</Badge></Td><Td>{e.sku} · {e.color} · {e.size}</Td><Td right>{fmtNum(e.qty)}</Td><Td>{e.supplier}</Td>
                    <Td>{e.order_id ? <Link className="font-semibold text-brand-700 underline" to={`/production/history?order=${e.order_id}`}>{e.code}</Link> : `Bao ${e.bag || '—'}`}</Td><Td>{e.actor}</Td><Td className="max-w-xs text-xs text-ink-500">{e.reason || e.note}</Td></tr>)}
                </Table>
              </Card>
            </>
          )}
          <Card title={`Xưởng còn thiếu theo lệnh (${d.debt_count} dòng, số hiện tại)`} padded={false}>
            {d.debt.length === 0 ? <div className="p-4"><Empty>Không còn dòng nào thiếu.</Empty></div> : (
              <Table head={[{ label: 'Lệnh' }, { label: 'Xưởng' }, { label: 'Mã · màu · size' }, { label: 'Đặt', right: true }, { label: 'Nhận', right: true }, { label: 'Còn thiếu', right: true }, { label: 'Hẹn giao' }]}>
                {d.debt.map((r, i) => <tr key={i}><Td><Copyable value={r.code} label="mã lệnh"><Link className="font-semibold text-brand-700 underline" to={`/production/history?order=${r.order_id}`}>{r.code}</Link></Copyable></Td><Td>{r.supplier}</Td><Td>{r.sku} · {r.color} · {r.size}</Td><Td right>{fmtNum(r.placed)}</Td><Td right>{fmtNum(r.received)}</Td><Td right className="font-semibold">{fmtNum(r.pending)}</Td><Td>{r.delivery ? fmtDate(r.delivery) : '—'} {r.overdue && <Badge tone="red">Quá hạn</Badge>}</Td></tr>)}
              </Table>
            )}
            <p className="px-4 py-2 text-xs text-ink-500">Bảng còn thiếu không bị cắt theo ngày nhận; hàng chưa đối chiếu không được trừ vào nợ lệnh.</p>
          </Card>
          {(d.entry_count > limit || d.debt_count > limit) && limit < 1000 && <Button variant="secondary" size="sm" onClick={() => setLimit(Math.min(1000, limit + 100))}>Xem thêm 100 dòng</Button>}
        </>
      )}
    </div>
  )
}
