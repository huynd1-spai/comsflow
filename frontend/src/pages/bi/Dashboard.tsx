import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat } from '../../components/ui'
import { KpiCard, ModuleChips, SeverityBadge, moduleName } from '../../components/bi-parts'
import { fmtDateTime, type Dashboard } from '../../components/bi-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'
import { MUTED, SERIES } from '../../lib/chart'

const CHANNELS: [string, string, string][] = [
  ['tiktok', 'TikTok', SERIES[1]], ['shopee', 'Shopee', SERIES[0]], ['retail', 'Bán lẻ', SERIES[2]], ['wholesale', 'Đơn sỉ', SERIES[3]], ['internal', 'Nội bộ', MUTED],
]
const DEPT_HINT: Record<string, string> = { 'Vận hành chung': 'Chất lượng dữ liệu gốc và vận hành chung' }

export default function BiDashboard() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['bi', 'dashboard', from, to], queryFn: () => get<Dashboard>('/bi/dashboard', { date_from: from, date_to: to }) })
  const d = q.data
  const failed = d?.modules.filter((m) => m.status === 'failed') ?? []
  const series = d?.charts.daily_revenue ?? []
  const used = CHANNELS.filter(([k]) => series.some((r) => Number(r[k] ?? 0) > 0))
  const byChannel = used.map(([k, name, color]) => ({ name, color, total: series.reduce((s, r) => s + Number(r[k] ?? 0), 0) }))

  return (
    <>
      <PageHeader
        title="Dashboard tổng quan"
        subtitle={`Kỳ ${fmtDate(from)} – ${fmtDate(to)}${d?.previous ? `, so sánh với ${fmtDate(d.previous.from)} – ${fmtDate(d.previous.to)}` : ''}. Đổi kỳ ở thanh trên cùng.`}
      />
      <div className="space-y-6">
        {q.isLoading && <Spinner label="Đang tổng hợp số liệu từ các phân hệ…" />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />

        {d && (
          <>
            <Card title="Nguồn dữ liệu của các phân hệ">
              <ModuleChips modules={d.modules} />
              {failed.length > 0 && (
                <div className="mt-3 space-y-2">
                  {failed.map((m) => <Notice key={m.module} tone="danger"><strong>{moduleName(m.module)}</strong> không trả được số liệu: {m.error}. Các phân hệ khác vẫn hiển thị bình thường.</Notice>)}
                </div>
              )}
              {d.modules.some((m) => m.status === 'missing') && <p className="mt-3 text-xs text-ink-500">Phân hệ “Chưa có dữ liệu KPI” sẽ tự xuất hiện ở đây khi được kích hoạt; dashboard không báo 0 thay cho số liệu chưa có.</p>}
            </Card>

            <section aria-label="Tóm tắt cảnh báo" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Stat label="Cảnh báo nghiêm trọng" value={fmtNum(d.alerts.danger)} tone={d.alerts.danger ? 'bad' : 'good'} sub="Chưa được xác nhận" />
              <Stat label="Cảnh báo" value={fmtNum(d.alerts.warning)} sub="Cần theo dõi" />
              <Stat label="Lưu ý" value={fmtNum(d.alerts.info)} sub="Thông tin thêm" />
              <Stat label="Đã xác nhận / hoãn" value={fmtNum(d.alerts.acknowledged)} sub="Ẩn cho tới khi điều kiện đổi" />
            </section>

            {d.alerts.top.length > 0 && (
              <Card title="Cảnh báo cần chú ý nhất" actions={<Link className="text-sm font-medium text-brand-600 hover:underline" to="/bi/alerts">Xem tất cả</Link>}>
                <ul className="divide-y divide-ink-100">
                  {d.alerts.top.map((a) => (
                    <li key={`${a.module}-${a.code}-${a.fingerprint}`} className="flex flex-wrap items-start gap-2 py-2 text-sm">
                      <SeverityBadge severity={a.severity} />
                      <span className="flex-1">{a.message} <span className="text-xs text-ink-500">· {moduleName(a.module)}</span></span>
                      {a.link && <Link className="text-xs font-medium text-brand-600 hover:underline" to={a.link}>Mở</Link>}
                    </li>
                  ))}
                </ul>
              </Card>
            )}

            {d.departments.length === 0 && <Empty>Chưa có chỉ số nào để hiển thị cho kỳ này.</Empty>}
            {d.departments.map((dep) => (
              <section key={dep.department} aria-label={`KPI ${dep.department}`}>
                <h2 className="mb-2 text-sm font-semibold text-ink-800">{dep.department}{DEPT_HINT[dep.department] && <span className="ml-2 text-xs font-normal text-ink-500">{DEPT_HINT[dep.department]}</span>}</h2>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">{dep.kpis.map((k) => <KpiCard key={`${k.module}-${k.key}`} kpi={k} />)}</div>
              </section>
            ))}

            <div className="grid gap-5 lg:grid-cols-3">
              <Card title="Doanh thu theo ngày và kênh (VND)" className="lg:col-span-2">
                {used.length > 0 ? (
                  <div className="h-64" role="img" aria-label={`Biểu đồ cột doanh thu theo ngày; tổng ${byChannel.map((c) => `${c.name} ${fmtVnd(c.total)}`).join(', ')}`}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={series}>
                        <CartesianGrid strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="date" tickFormatter={(v: string) => v.slice(8) + '/' + v.slice(5, 7)} fontSize={11} />
                        <YAxis tickFormatter={(v: number) => (v >= 1e6 ? `${(v / 1e6).toFixed(0)}tr` : fmtNum(v))} fontSize={11} width={48} />
                        <Tooltip formatter={(v) => fmtVnd(Number(v))} labelFormatter={(l) => fmtDate(String(l))} />
                        <Legend />
                        {used.map(([k, name, color]) => <Bar key={k} dataKey={k} name={name} stackId="rev" fill={color} />)}
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                ) : <Empty>Chưa có doanh thu đơn hàng trong kỳ.</Empty>}
                <p className="mt-2 text-xs text-ink-500">Chỉ tính đơn có doanh thu (không gồm Nháp, Đã hủy, Hoàn/trả). Đơn TikTok/Shopee lấy từ file đã nhập, chưa có kết nối API sàn.</p>
              </Card>
              <Card title="Tỷ trọng doanh thu theo kênh">
                {byChannel.length > 0 ? (
                  <ul className="space-y-3">
                    {byChannel.map((c) => {
                      const sum = byChannel.reduce((s, x) => s + x.total, 0)
                      const pct = sum ? (c.total / sum) * 100 : 0
                      return (
                        <li key={c.name}>
                          <div className="flex justify-between text-sm"><span>{c.name}</span><span className="num">{fmtVnd(c.total)} · {pct.toFixed(0)}%</span></div>
                          <div className="mt-1 h-2 rounded-full bg-ink-100"><div className="h-2 rounded-full" style={{ width: `${pct}%`, background: c.color }} /></div>
                        </li>
                      )
                    })}
                  </ul>
                ) : <Empty>Chưa có dữ liệu.</Empty>}
              </Card>
            </div>

            <div className="space-y-2" aria-label="Ghi chú về số liệu">
              {d.notes.map((n) => <Notice key={n} tone="info">{n}</Notice>)}
              <p className="text-xs text-ink-500">Số liệu tải lúc {fmtDateTime(new Date(q.dataUpdatedAt).toISOString())}. Cảnh báo đã xác nhận được tính ở mục “Đã xác nhận / hoãn”.</p>
            </div>
          </>
        )}
      </div>
    </>
  )
}
