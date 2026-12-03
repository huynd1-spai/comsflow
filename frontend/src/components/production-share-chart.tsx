// Chart view of "Tỷ trọng mã chờ sản xuất": a donut of the code shares and, for the chosen code, colour × size bars.
// Everything is clickable; the list view of the same report is the accessible table.
import { Cell, Bar, BarChart, CartesianGrid, Legend, Pie, PieChart, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'
import { MUTED, SERIES } from '../lib/chart'
import { fmtDate, fmtNum } from '../lib/format'
import { SIZES } from './production-model'
import type { ShareProduct } from './production-order-reports'
import { Badge, Card, Copyable, Empty, Table, Td } from './ui'

const pct = (v: number) => `${(v * 100).toFixed(1).replace('.', ',')}%`
const TOP = SERIES.length

export function ShareChart({ products, basis, picked, onPick, onOpenOrder }:
  { products: ShareProduct[]; basis: 'pending' | 'placed'; picked: string | null; onPick: (sku: string | null) => void; onOpenOrder: (id: string) => void }) {
  const head = products.slice(0, TOP)
  const rest = products.slice(TOP)
  const raw = [...head.map((p, i) => ({ sku: p.sku, value: p[basis], fill: SERIES[i] as string })),
    ...(rest.length ? [{ sku: `Khác (${rest.length} mã)`, value: rest.reduce((n, p) => n + p[basis], 0), fill: MUTED }] : [])]
  const total = raw.reduce((n, s) => n + s.value, 0)
  /** Fractions (0..1) of the chosen basis, so the chart, the legend and the badge always agree with each other. */
  const slices = raw.map((s) => ({ ...s, share: total ? s.value / total : 0 }))
  const chosen = products.find((p) => p.sku === picked) ?? null
  const grid = chosen?.colors.map((c) => ({ color: c.color, ...Object.fromEntries(SIZES.map((s) => [s, c.quantities[s] ?? 0])) })) ?? []
  const label = basis === 'pending' ? 'còn chờ' : 'đã đặt'

  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card title="Tỷ trọng theo mã" description={`Phần trăm số ${label}, đơn vị: sản phẩm. Bấm một phần để xem chi tiết mã đó.`}>
        <div className="h-72" role="img" aria-label={`Biểu đồ tròn tỷ trọng ${label} theo mã: ${slices.map((s) => `${s.sku} ${pct(s.share)}`).join(', ')}. Dạng danh sách có đủ số liệu.`}>
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie data={slices} dataKey="value" nameKey="sku" innerRadius="58%" outerRadius="88%" paddingAngle={1} stroke="#fff" strokeWidth={2} cursor="pointer"
                onClick={(d) => { const sku = String((d as unknown as { sku: string }).sku); if (!sku.startsWith('Khác')) onPick(picked === sku ? null : sku) }}>
                {slices.map((s) => <Cell key={s.sku} fill={s.fill} opacity={!picked || picked === s.sku ? 1 : 0.35} />)}
              </Pie>
              <ChartTooltip formatter={(v, name) => [`${fmtNum(Number(v))} sản phẩm (${pct(total ? Number(v) / total : 0)})`, name]} />
            </PieChart>
          </ResponsiveContainer>
        </div>
        <ul className="mt-2 grid gap-1 sm:grid-cols-2" aria-label="Chú thích">
          {slices.map((s) => (
            <li key={s.sku}>
              <button type="button" disabled={s.sku.startsWith('Khác')} aria-pressed={picked === s.sku} onClick={() => onPick(picked === s.sku ? null : s.sku)}
                className="flex min-h-9 w-full items-center gap-2 rounded-lg px-2 text-left text-sm hover:bg-subtle disabled:cursor-default aria-pressed:bg-brand-50">
                <span className="h-3 w-3 shrink-0 rounded-sm" style={{ background: s.fill }} aria-hidden />
                <b className="min-w-0 flex-1 truncate">{s.sku}</b><span className="num text-ink-500">{fmtNum(s.value)} · {pct(s.share)}</span>
              </button>
            </li>
          ))}
        </ul>
      </Card>

      <Card title={chosen ? `Chi tiết mã ${chosen.sku}` : 'Chi tiết mã'} description={chosen ? `Màu × size, số ${label}.` : 'Chọn một mã ở biểu đồ bên trái.'}>
        {!chosen ? <Empty>Bấm một phần của biểu đồ tròn hoặc một dòng chú thích để xem màu, size và các lệnh đang chứa mã đó.</Empty> : (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2 text-sm">
              <Badge tone="brand" icon={false}>Tỷ trọng {pct(total ? chosen[basis] / total : 0)}</Badge><Badge icon={false}>Đã đặt {fmtNum(chosen.placed)}</Badge><Badge icon={false}>Đã nhận {fmtNum(chosen.received)}</Badge>
              <Badge tone="amber" icon={false}>Còn chờ {fmtNum(chosen.pending)}</Badge>{chosen.overdue_orders > 0 && <Badge tone="red">{chosen.overdue_orders} lệnh quá hạn</Badge>}
            </div>
            <div className="h-56" role="img" aria-label={`Biểu đồ cột chồng màu và size của ${chosen.sku}`}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={grid} layout="vertical" maxBarSize={28}>
                  <CartesianGrid horizontal={false} /><XAxis type="number" tickFormatter={(v) => fmtNum(Number(v))} /><YAxis type="category" dataKey="color" width={96} tick={{ fontSize: 12 }} />
                  <ChartTooltip formatter={(v, name) => [`${fmtNum(Number(v))} sản phẩm`, `Size ${name}`]} /><Legend />
                  {SIZES.map((s, i) => <Bar key={s} dataKey={s} name={s} stackId="size" fill={SERIES[i]} stroke="#fff" strokeWidth={1} />)}
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="overflow-hidden rounded-lg border border-ink-100">
              <Table head={[{ label: 'Lệnh' }, { label: 'Xưởng' }, { label: 'Hẹn giao' }, { label: 'Còn chờ', right: true }]}>
                {chosen.sources.map((s) => (
                  <tr key={s.id}>
                    <Td><Copyable value={s.code} label="mã lệnh"><button type="button" className="font-semibold text-brand-700 hover:underline" onClick={() => onOpenOrder(s.id)}>{s.code}</button></Copyable></Td>
                    <Td>{s.supplier}</Td><Td className="whitespace-nowrap">{s.delivery ? fmtDate(s.delivery) : '—'}{s.overdue && <> <Badge tone="red">Quá hạn</Badge></>}</Td><Td right>{fmtNum(s.pending)}</Td>
                  </tr>
                ))}
              </Table>
            </div>
          </div>
        )}
      </Card>
    </div>
  )
}
