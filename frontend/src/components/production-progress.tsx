// "Quản lý tiến độ sản xuất": how far every running order is, by workshop (chart) and by order (list).
import { useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'
import { SERIES, STATUS } from '../lib/chart'
import { fmtDate, fmtNum, todayIso } from '../lib/format'
import type { Order } from './production-model'
import { Badge, Card, Copyable, Empty, Stat, Table, Td } from './ui'

const DAY = 86_400_000
const daysTo = (iso: string) => Math.round((Date.parse(iso) - Date.parse(todayIso())) / DAY)

export function ProgressBoard({ orders, onOpen }: { orders: Order[]; onOpen: (id: string) => void }) {
  const [supplier, setSupplier] = useState('')
  const running = useMemo(() => orders.filter((o) => !o.deleted_at && !o.cancelled && !o.closure && o.stage !== 'Nháp' && o.totals.placed > 0), [orders])
  const bySupplier = useMemo(() => {
    const m = new Map<string, { supplier: string; received: number; pending: number; orders: number; overdue: number }>()
    for (const o of running) {
      const r = m.get(o.supplier) ?? { supplier: o.supplier || 'Chưa rõ xưởng', received: 0, pending: 0, orders: 0, overdue: 0 }
      r.received += Math.min(o.totals.received, o.totals.placed); r.pending += o.totals.pending; r.orders += 1; r.overdue += o.overdue ? 1 : 0
      m.set(o.supplier, r)
    }
    return [...m.values()].sort((a, b) => b.pending - a.pending)
  }, [running])
  const shown = running.filter((o) => !supplier || o.supplier === supplier)
    .sort((a, b) => Number(b.overdue) - Number(a.overdue) || (a.delivery ?? '9999').localeCompare(b.delivery ?? '9999') || a.code.localeCompare(b.code))
  const sum = (f: (o: Order) => number) => shown.reduce((n, o) => n + f(o), 0)
  const placed = sum((o) => o.totals.placed), got = sum((o) => Math.min(o.totals.received, o.totals.placed))

  return (
    <div className="space-y-6">
      <section aria-label="Tổng hợp tiến độ" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Lệnh đang chạy" value={fmtNum(shown.length)} unit="lệnh" info="Lệnh đã xác nhận, chưa chốt hoàn tất, chưa hủy và chưa xóa." />
        <Stat label="Quá hạn giao" value={fmtNum(shown.filter((o) => o.overdue).length)} unit="lệnh" tone={shown.some((o) => o.overdue) ? 'bad' : 'good'} info="Lệnh còn hàng chờ mà ngày hẹn giao đã qua." />
        <Stat label="Còn chờ" value={fmtNum(sum((o) => o.totals.pending))} unit="sản phẩm" info="Số đặt trừ số thực nhận, theo từng lệnh đang chạy." />
        <Stat label="Đã về so với đặt" value={placed ? `${Math.round((got / placed) * 100)}%` : '—'} sub={`${fmtNum(got)} / ${fmtNum(placed)} sản phẩm`} info="Số thực nhận (không vượt số đặt) chia số đặt. Nhận hàng chưa phải là đạt QC." />
      </section>

      <Card title="Tiến độ theo xưởng" description={supplier ? `Đang xem xưởng ${supplier}. Bấm lại cột đó để bỏ lọc.` : 'Đơn vị: sản phẩm. Bấm một cột để chỉ xem các lệnh của xưởng đó.'}>
        {!bySupplier.length ? <Empty>Chưa có lệnh nào đang chạy.</Empty> : (
          <div className="h-72" role="img" aria-label={`Biểu đồ cột chồng, ${bySupplier.length} xưởng, số đã về và số còn chờ. Bảng chi tiết ở phía dưới.`}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={bySupplier} maxBarSize={48}>
                <CartesianGrid vertical={false} /><XAxis dataKey="supplier" interval={0} tick={{ fontSize: 12 }} /><YAxis width={48} tickFormatter={(v) => fmtNum(Number(v))} />
                <ChartTooltip formatter={(v, name) => [`${fmtNum(Number(v))} sản phẩm`, name]} /><Legend />
                <Bar dataKey="received" name="Đã về" stackId="p" fill={STATUS.good} stroke="#fff" strokeWidth={1} cursor="pointer" onClick={(d) => { const s = String((d as unknown as { supplier: string }).supplier); setSupplier((cur) => (cur === s ? '' : s)) }} />
                <Bar dataKey="pending" name="Còn chờ" stackId="p" fill={SERIES[0]} stroke="#fff" strokeWidth={1} cursor="pointer" onClick={(d) => { const s = String((d as unknown as { supplier: string }).supplier); setSupplier((cur) => (cur === s ? '' : s)) }} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>

      <Card title="Tiến độ từng lệnh" description="Lệnh quá hạn xếp trước, rồi theo ngày hẹn giao." padded={false}>
        {!shown.length ? <div className="p-5"><Empty>Không có lệnh phù hợp.</Empty></div> : (
          <Table paginate unit="lệnh" resetKey={supplier} head={[{ label: 'Lệnh' }, { label: 'Xưởng' }, { label: 'Hẹn giao' }, { label: 'Đã về / đặt' }, { label: 'Tiến độ' }, { label: 'Còn chờ', right: true }, { label: 'Tình trạng' }]}>
            {shown.map((o) => {
              const pct = o.totals.placed ? Math.min(100, Math.round((Math.min(o.totals.received, o.totals.placed) / o.totals.placed) * 100)) : 0
              const left = o.delivery ? daysTo(o.delivery) : null
              return (
                <tr key={o.id}>
                  <Td><Copyable value={o.code} label="mã lệnh"><button type="button" className="font-semibold text-brand-700 hover:underline" onClick={() => onOpen(o.id)}>{o.code}</button></Copyable></Td>
                  <Td>{o.supplier}</Td>
                  <Td className="whitespace-nowrap">{o.delivery ? fmtDate(o.delivery) : <span className="text-ink-500">Chưa hẹn</span>}</Td>
                  <Td className="num whitespace-nowrap">{fmtNum(Math.min(o.totals.received, o.totals.placed))} / {fmtNum(o.totals.placed)}</Td>
                  <Td className="min-w-32"><div className="h-2 overflow-hidden rounded-full bg-muted" role="img" aria-label={`Đã về ${pct}%`}><div className="h-full rounded-full bg-brand-500" style={{ width: `${pct}%` }} /></div><span className="num text-xs text-ink-500">{pct}%</span></Td>
                  <Td right>{fmtNum(o.totals.pending)}</Td>
                  <Td>{o.overdue ? <Badge tone="red">Quá hạn{left !== null ? ` ${Math.abs(left)} ngày` : ''}</Badge> : o.totals.pending === 0 ? <Badge tone="green">Đã về đủ</Badge> : left !== null ? <Badge tone={left <= 3 ? 'amber' : 'gray'}>{left <= 0 ? 'Đến hạn hôm nay' : `Còn ${left} ngày`}</Badge> : <Badge tone="gray">Chưa hẹn giao</Badge>}</Td>
                </tr>
              )
            })}
          </Table>
        )}
      </Card>
    </div>
  )
}
