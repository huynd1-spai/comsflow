// "Đặt và thực nhận theo tuần": the same source rows as the two figures on the dashboard, added up by week. Ordered goods are
// dated by the order, received goods by the receipt.
import { useQuery } from '@tanstack/react-query'
import { BarChart3, List } from 'lucide-react'
import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { DrillRow } from './production-quality-model'
import { Card, Empty, ErrorBox, Segmented, Spinner, Table, Td } from './ui'
import { get } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'

const WEEKS = 12
const ORDERED = '#ea580c', RECEIVED = '#2563eb' // checked with the dataviz validator on white

/** Monday of the week of an ISO date. */
function weekOf(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7))
  return d.toISOString().slice(0, 10)
}
const nextWeek = (iso: string) => { const d = new Date(`${iso}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + 7); return d.toISOString().slice(0, 10) }

export function WeeklyChart({ filters }: { filters: Record<string, string> }) {
  const [table, setTable] = useState<'chart' | 'table'>('chart')
  const rows = (metric: string) => ({ queryKey: ['production', 'dashboard-rows', metric, filters], queryFn: () => get<{ rows: DrillRow[] }>('/production/dashboard/rows', { ...filters, metric }) })
  const ordered = useQuery(rows('ordered'))
  const received = useQuery(rows('received_new'))

  const sums = new Map<string, { ordered: number; received: number }>()
  const add = (list: DrillRow[] | undefined, key: 'ordered' | 'received') => {
    for (const r of list ?? []) {
      if (!r.date) continue
      const w = weekOf(r.date)
      const slot = sums.get(w) ?? { ordered: 0, received: 0 }
      slot[key] += r.qty
      sums.set(w, slot)
    }
  }
  add(ordered.data?.rows, 'ordered')
  add(received.data?.rows, 'received')
  const keys = [...sums.keys()].sort()
  const weeks: { week: string; label: string; ordered: number; received: number }[] = []
  // weeks without goods stay on the axis as empty columns
  for (let w = keys[0]; w && w <= keys[keys.length - 1]; w = nextWeek(w)) weeks.push({ week: w, label: `${w.slice(8, 10)}/${w.slice(5, 7)}`, ...(sums.get(w) ?? { ordered: 0, received: 0 }) })
  const shown = weeks.slice(-WEEKS)

  return (
    <Card title="Đặt và thực nhận theo tuần" description={`${weeks.length > WEEKS ? `${WEEKS} tuần gần nhất. ` : ''}Đặt tính theo tuần lập lệnh, thực nhận theo tuần nhận hàng, cùng bộ lọc.`}
      actions={<>
        <span className="mr-2 flex items-center gap-3 text-[13px] text-ink-700"><span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-[3px]" style={{ background: ORDERED }} aria-hidden />Đặt</span><span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-[3px]" style={{ background: RECEIVED }} aria-hidden />Thực nhận</span></span>
        <Segmented label="Cách xem" value={table} onChange={setTable} options={[['chart', <><BarChart3 className="h-4 w-4" aria-hidden />Biểu đồ</>], ['table', <><List className="h-4 w-4" aria-hidden />Bảng</>]]} />
      </>} padded={false}>
      <ErrorBox error={ordered.error ?? received.error} />
      {ordered.isLoading || received.isLoading ? <div className="p-4"><Spinner /></div> : !shown.length ? <div className="p-4"><Empty>Chưa có số liệu trong phạm vi này.</Empty></div>
        : table === 'table' ? (
          <Table head={[{ label: 'Tuần từ ngày' }, { label: 'Đặt', right: true }, { label: 'Thực nhận', right: true }]}>
            {shown.map((w) => <tr key={w.week}><Td>{fmtDate(w.week)}</Td><Td right>{fmtNum(w.ordered)}</Td><Td right>{fmtNum(w.received)}</Td></tr>)}
          </Table>
        ) : (
          <div className="h-64 px-2 pb-2 pt-4" role="img" aria-label="Biểu đồ số lượng đặt và thực nhận theo tuần">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={shown} barGap={2} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="label" tickLine={false} />
                <YAxis width={44} axisLine={false} tickLine={false} tickFormatter={fmtNum} />
                <Tooltip formatter={(v) => `${fmtNum(Number(v))} sp`} labelFormatter={(l) => `Tuần ${l}`} />
                <Bar dataKey="ordered" name="Đặt" fill={ORDERED} radius={[4, 4, 0, 0]} maxBarSize={22} />
                <Bar dataKey="received" name="Thực nhận" fill={RECEIVED} radius={[4, 4, 0, 0]} maxBarSize={22} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
    </Card>
  )
}
