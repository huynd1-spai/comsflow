import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { CHANNEL_LABEL, fmtDec, fmtTrend, type Analysis } from '../../components/production-model'
import { Badge, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'

const COLORS = ['#eb690b', '#545454', '#0ea5e9', '#10b981', '#a855f7', '#f59e0b']
const ABC_TONE = { A: 'green', B: 'amber', C: 'gray' } as const

export default function ProductionAnalysis() {
  const { from, to } = usePeriod()
  const [mode, setMode] = useState<'day' | 'week'>('day')
  const q = useQuery({ queryKey: ['production', 'analysis', from, to], queryFn: () => get<Analysis>('/production/analysis', { date_from: from, date_to: to }) })
  const a = q.data
  const series = a ? (mode === 'day' ? a.days.map((d) => ({ label: d.date.slice(5), units: d.units })) : a.weeks.map((w) => ({ label: `Tuần ${w.week.slice(5)}`, units: w.units }))) : []
  const top = a?.products.filter((p) => p.units > 0).slice(0, 10).map((p) => ({ name: p.product_code, units: p.units })) ?? []
  const pie = a?.channels.map((c) => ({ name: CHANNEL_LABEL[c.channel] ?? c.channel, value: c.units })) ?? []

  return (
    <>
      <PageHeader title="Phân tích bán hàng" subtitle={`Số lượng bán theo sản phẩm trong kỳ ${fmtDate(from)} – ${fmtDate(to)} (đổi kỳ ở thanh trên cùng).`} />
      <div className="space-y-4">
        <Notice tone="info">{a?.source_note ?? 'Số liệu lấy từ đơn hàng đã nhập (TikTok/Shopee từ file, chưa có kết nối API) và đơn tạo trong ERP.'} Số lượng là đơn vị bán (một set tính là 1).</Notice>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {a && (
          <>
            <section aria-label="Tổng hợp" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Tổng đã bán" value={fmtNum(a.total_units)} sub="đơn vị bán trong kỳ" />
              <Stat label="Sản phẩm có bán" value={a.products.filter((p) => p.units > 0).length} />
              <Stat label="Nhóm A" value={a.abc_counts.A} sub="~80% sản lượng bán" />
              <Stat label="Nhóm B / C" value={`${a.abc_counts.B} / ${a.abc_counts.C}`} sub="B tới 95%, còn lại C" />
            </section>

            {a.total_units === 0 ? <Empty>Chưa có số liệu bán hàng trong kỳ. Nhập file đơn TikTok/Shopee ở Tài chính &gt; Trung tâm dữ liệu hoặc tạo đơn trong ERP.</Empty> : (
              <>
                <div className="grid gap-4 lg:grid-cols-3">
                  <Card className="lg:col-span-2" title="Số lượng bán" actions={<div className="flex gap-1" role="group" aria-label="Chu kỳ">
                    {(['day', 'week'] as const).map((m) => <button key={m} onClick={() => setMode(m)} aria-pressed={mode === m} className={`rounded-lg px-2.5 py-1 text-xs font-medium ${mode === m ? 'bg-brand-500 text-white' : 'text-ink-700 hover:bg-ink-100'}`}>{m === 'day' ? 'Theo ngày' : 'Theo tuần'}</button>)}</div>}>
                    <div className="h-64" role="img" aria-label="Biểu đồ số lượng bán theo thời gian">
                      <ResponsiveContainer width="100%" height="100%"><LineChart data={series} margin={{ left: 0, right: 8, top: 8 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e8e5e2" /><XAxis dataKey="label" tick={{ fontSize: 11 }} minTickGap={16} /><YAxis tick={{ fontSize: 11 }} width={40} allowDecimals={false} />
                        <Tooltip formatter={(v) => [fmtNum(Number(v)), 'Đã bán']} /><Line type="monotone" dataKey="units" stroke="#eb690b" strokeWidth={2} dot={mode === 'week'} /></LineChart></ResponsiveContainer>
                    </div>
                  </Card>
                  <Card title="Cơ cấu kênh">
                    <div className="h-64" role="img" aria-label="Biểu đồ cơ cấu kênh bán">
                      <ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={pie} dataKey="value" nameKey="name" innerRadius={45} outerRadius={80} paddingAngle={2}>
                        {pie.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}</Pie><Tooltip formatter={(v) => fmtNum(Number(v))} /><Legend /></PieChart></ResponsiveContainer>
                    </div>
                  </Card>
                </div>
                <Card title="Top sản phẩm bán chạy">
                  <div className="h-64" role="img" aria-label="Biểu đồ top sản phẩm">
                    <ResponsiveContainer width="100%" height="100%"><BarChart data={top} margin={{ left: 0, right: 8, top: 8 }}><CartesianGrid strokeDasharray="3 3" stroke="#e8e5e2" />
                      <XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} width={40} /><Tooltip formatter={(v) => [fmtNum(Number(v)), 'Đã bán']} /><Bar dataKey="units" fill="#545454" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer>
                  </div>
                </Card>
              </>
            )}

            <Card title="Chi tiết theo sản phẩm" padded={false}>
              <Table head={[{ label: 'Sản phẩm' }, { label: 'ABC' }, { label: 'Đã bán', right: true }, { label: 'Tỷ trọng', right: true }, { label: '7 ngày / ngày', right: true }, { label: '14 ngày / ngày', right: true }, { label: '30 ngày / ngày', right: true },
                { label: 'Xu hướng 7 ngày', right: true }, { label: 'Kênh' }, { label: 'Tồn', right: true }, { label: 'Sell-through', right: true }]}>
                {a.products.map((p) => (
                  <tr key={p.product_code}><Td><b>{p.product_code}</b><div className="text-xs text-ink-500">{p.name}</div></Td><Td><Badge tone={ABC_TONE[p.abc]}>{p.abc}</Badge></Td>
                    <Td right>{fmtNum(p.units)}</Td><Td right>{fmtPct(p.share)}</Td><Td right>{fmtDec(p.v7)}</Td><Td right>{fmtDec(p.v14)}</Td><Td right>{fmtDec(p.v30)}</Td>
                    <Td right className={p.trend_pct != null && p.trend_pct < -0.2 ? 'text-rose-600' : p.trend_pct != null && p.trend_pct > 0.2 ? 'text-emerald-600' : ''}>{fmtTrend(p.trend_pct)}</Td>
                    <Td className="text-xs">{Object.entries(p.channels).map(([c, n]) => `${CHANNEL_LABEL[c] ?? c} ${fmtNum(n)}`).join(' · ') || '—'}</Td>
                    <Td right>{fmtNum(p.on_hand)}</Td><Td right>{p.sell_through == null ? '—' : fmtPct(p.sell_through, 0)}</Td></tr>
                ))}
              </Table>
            </Card>
            <ul className="space-y-1 text-xs text-ink-500"><li>{a.velocity_note}</li><li>Sell-through = đã bán ÷ (đã bán + tồn sổ kho hiện tại); chỉ chính xác khi tồn kho được cập nhật đầy đủ.</li>
              <li>Xu hướng = 7 ngày gần nhất so với 7 ngày liền trước ("mới" = kỳ trước chưa có bán).</li></ul>
          </>
        )}
      </div>
    </>
  )
}
