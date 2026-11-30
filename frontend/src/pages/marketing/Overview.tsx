import { useQuery } from '@tanstack/react-query'

import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, Bar, BarChart } from 'recharts'
import { Link } from 'react-router-dom'
import { fmtRoi, type Overview as OverviewData, type PerfGroup } from '../../components/marketing-model'
import { DataNote } from '../../components/marketing-ui'
import { MarketingDashboard } from '../../components/marketing-dashboard'
import { Button, Card, Empty, ErrorBox, Notice, PageHeader, PeriodPicker, Spinner, Stat, Table, Td } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtNum, fmtPct, fmtVnd } from '../../lib/format'
import { SERIES } from '../../lib/chart'
import { useKept } from '../../lib/kept'

const short = (v: number) => (Math.abs(v) >= 1e9 ? `${(v / 1e9).toFixed(1)}tỷ` : Math.abs(v) >= 1e6 ? `${Math.round(v / 1e6)}tr` : String(v))

function Ranking({ title, rows, empty, metric }: { title: string; rows: PerfGroup[]; empty: string; metric: 'roi' | 'gmv' }) {
  return (
    <Card title={title} padded={false}>
      {rows.length === 0 ? <div className="p-4"><Empty>{empty}</Empty></div> : (
        <Table paginate unit="KOC" pageParam="p21" head={[{ label: 'KOC' }, { label: 'Đã chi', right: true }, { label: 'GMV (nhập)', right: true }, { label: 'Đơn', right: true }, { label: 'ROI', right: true }, { label: 'CPO', right: true }]}>
          {rows.map((r) => (
            <tr key={r.key}><Td>{r.name}</Td><Td right>{fmtNum(r.spend)}</Td><Td right className={metric === 'gmv' ? 'font-semibold' : ''}>{fmtNum(r.gmv)}</Td><Td right>{fmtNum(r.orders)}</Td>
              <Td right className={metric === 'roi' ? 'font-semibold' : ''}>{fmtRoi(r.roi)}</Td><Td right>{r.cpo == null ? '—' : fmtNum(r.cpo)}</Td></tr>
          ))}
        </Table>
      )}
    </Card>
  )
}

/** Optional extra: numbers from per-video content and cash payments in the period of the top bar. */
function VideoPerformance() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['marketing', 'overview', from, to], queryFn: () => get<OverviewData>('/marketing/reports/overview', { date_from: from, date_to: to }) })
  const d = q.data
  const k = d?.kpis
  const trend = (d?.trend.points ?? []).map((p) => ({ name: d?.trend.granularity === 'day' ? p.label.slice(5).split('-').reverse().join('/') : p.label, GMV: p.gmv, 'Đã chi': p.spend, 'Lượt xem': p.views }))
  const topGmv = (d?.top_koc_gmv ?? []).map((r) => ({ name: r.name, GMV: r.gmv, 'Đã chi': r.spend }))

  return (
    <>
      <div className="mb-3"><PeriodPicker /></div>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && k && (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Chiến dịch đang chạy" info="Chiến dịch đang ở trạng thái chạy." value={String(k.active_campaigns)} sub={<Link to="/marketing/campaigns" className="underline">Xem chiến dịch</Link>} />
            <Stat label="Chi phí đã trả" info="Tổng thanh toán KOC đã trả trong kỳ, trừ khoản hoàn lại. Đơn vị đồng." value={fmtVnd(k.spend)} sub="Thanh toán đã trả trong kỳ (trừ hoàn lại)" />
            <Stat label="GMV theo video" info="Doanh số gắn với video và LIVE từ file đã nhập hoặc nhập tay. Không phải lợi nhuận." value={fmtVnd(k.gmv)} sub={`${fmtNum(k.orders)} đơn · từ dữ liệu nhập / nhập tay`} />
            <Stat label="ROI video (GMV / đã trả)" info="GMV theo video chia cho chi phí đã trả. Chỉ tính được khi đã có chi phí." value={fmtRoi(k.roi)} tone={k.roi == null ? undefined : k.roi >= 1 ? 'good' : 'bad'} sub={k.cpo != null ? `CPO ${fmtVnd(k.cpo)} / đơn` : 'Chưa tính được (chưa chi hoặc chưa có đơn)'} />
            <Stat label="Công nợ KOC còn phải trả" info="Số tiền còn nợ trên các khoản thanh toán chưa trả hết. Đơn vị đồng." value={fmtVnd(k.outstanding_payables)} sub={<Link to="/marketing/payments" className="underline">Đối soát</Link>} />
            <Stat label="Khoản quá hạn" info="Số khoản thanh toán đã qua hạn mà chưa trả hết." value={String(k.overdue_payments)} tone={k.overdue_payments ? 'bad' : 'good'} sub={k.overdue_payments ? fmtVnd(k.overdue_amount) : 'Không có khoản quá hạn'} />
            <Stat label="Booking hoàn thành đúng hạn" value={k.on_time_rate == null ? '—' : fmtPct(k.on_time_rate, 0)} sub={k.on_time_total ? `${k.on_time}/${k.on_time_total} booking có hạn giao trong kỳ` : 'Chưa có booking giao trong kỳ'} />
            <Stat label="Nội dung được tính" value={fmtNum(d.data_basis.content_counted)} sub={`${d.data_basis.from_import} từ file đã nhập · ${d.data_basis.manual} nhập tay`} />
          </div>
          <DataNote>{d.data_basis.note} ROI theo kỳ: chi phí tính theo ngày trả, GMV tính theo ngày đăng, nên một kỳ ngắn có thể lệch nhau.</DataNote>
          {d.kpis.overdue_payments > 0 && <Notice tone="warning">Có {k.overdue_payments} khoản thanh toán quá hạn ({fmtVnd(k.overdue_amount)}). <Link to="/marketing/payments" className="font-medium underline">Xử lý ở Đối soát</Link></Notice>}

          <Card title={`Xu hướng theo ${d.trend.granularity === 'day' ? 'ngày' : 'tháng'}: GMV và chi phí`}>
            {trend.length === 0 ? <Empty>Chưa có dữ liệu trong kỳ. Nhập nội dung hoặc file ở TikTok Data Center, và ghi nhận thanh toán.</Empty> : (
              <div className="h-72" role="img" aria-label="Biểu đồ GMV và chi phí theo thời gian">
                <ResponsiveContainer width="100%" height="100%"><LineChart data={trend}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="name" /><YAxis tickFormatter={short} width={48} /><Tooltip formatter={(v) => fmtNum(Number(v))} /><Legend />
                  <Line type="monotone" dataKey="GMV" stroke={SERIES[0]} strokeWidth={2} dot={trend.length < 20} /><Line type="monotone" dataKey="Đã chi" stroke={SERIES[1]} strokeWidth={2} dot={trend.length < 20} /></LineChart></ResponsiveContainer>
              </div>
            )}
          </Card>

          <div className="grid gap-5 xl:grid-cols-2">
            <Ranking title="Top KOC theo ROI (đã có chi phí)" rows={d.top_koc_roi} empty="Chưa có KOC nào có chi phí trong kỳ." metric="roi" />
            <Ranking title="KOC hiệu quả thấp nhất (ROI thấp)" rows={d.worst_koc} empty="Chưa có KOC nào có chi phí trong kỳ." metric="roi" />
          </div>
          <div className="grid gap-5 xl:grid-cols-2">
            <Ranking title="Top KOC theo GMV" rows={d.top_koc_gmv} empty="Chưa có GMV trong kỳ." metric="gmv" />
            <Card title="GMV và chi phí của top KOC">
              {topGmv.length === 0 ? <Empty>Chưa có dữ liệu.</Empty> : (
                <div className="h-60" role="img" aria-label="Biểu đồ GMV và chi phí của top KOC"><ResponsiveContainer width="100%" height="100%"><BarChart data={topGmv}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="name" interval={0} tick={{ fontSize: 11 }} /><YAxis tickFormatter={short} width={48} /><Tooltip formatter={(v) => fmtNum(Number(v))} /><Legend />
                  <Bar dataKey="GMV" fill={SERIES[0]} /><Bar dataKey="Đã chi" fill={SERIES[1]} /></BarChart></ResponsiveContainer></div>
              )}
            </Card>
          </div>

          <Card title="Hiệu quả theo chiến dịch" padded={false}>
            {d.campaigns.length === 0 ? <div className="p-4"><Empty>Chưa có chiến dịch có booking.</Empty></div> : (
              <Table paginate unit="chiến dịch" pageParam="p86" head={[{ label: 'Chiến dịch' }, { label: 'Booking', right: true }, { label: 'Đã chi', right: true }, { label: 'GMV (nhập)', right: true }, { label: 'Đơn', right: true }, { label: 'ROI', right: true }, { label: 'CPO', right: true }, { label: 'Tương tác', right: true }]}>
                {d.campaigns.map((c) => <tr key={c.key}><Td>{c.name}</Td><Td right>{c.bookings}</Td><Td right>{fmtNum(c.spend)}</Td><Td right>{fmtNum(c.gmv)}</Td><Td right>{fmtNum(c.orders)}</Td><Td right>{fmtRoi(c.roi)}</Td><Td right>{c.cpo == null ? '—' : fmtNum(c.cpo)}</Td><Td right>{fmtPct(c.engagement, 2)}</Td></tr>)}
              </Table>
            )}
          </Card>
          <Card title="Hiệu quả theo agency" padded={false}>
            {d.agencies.length === 0 ? <div className="p-4"><Empty>Chưa có booking qua agency.</Empty></div> : (
              <Table paginate unit="agency" pageParam="p93" head={[{ label: 'Agency' }, { label: 'Booking', right: true }, { label: 'Đã chi', right: true }, { label: 'GMV (nhập)', right: true }, { label: 'ROI', right: true }, { label: 'Công nợ còn lại', right: true }]}>
                {d.agencies.map((c) => <tr key={c.key}><Td>{c.name}</Td><Td right>{c.bookings}</Td><Td right>{fmtNum(c.spend)}</Td><Td right>{fmtNum(c.gmv)}</Td><Td right>{fmtRoi(c.roi)}</Td><Td right>{fmtNum(c.outstanding)}</Td></tr>)}
              </Table>
            )}
          </Card>
        </div>
      )}
    </>
  )
}

export default function Overview() {
  const [tab, setTab] = useKept<'hub' | 'video'>('Overview.tab', 'hub')
  return (
    <>
      <PageHeader title="Tổng quan & hiệu quả" subtitle="KOC, đơn hàng mẫu và GMV Affiliate theo kỳ báo cáo." />
      <div className="space-y-6">
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Chế độ xem">
          <Button size="sm" role="tab" aria-selected={tab === 'hub'} variant={tab === 'hub' ? 'primary' : 'secondary'} onClick={() => setTab('hub')}>Điều hành KOC</Button>
          <Button size="sm" role="tab" aria-selected={tab === 'video'} variant={tab === 'video' ? 'primary' : 'secondary'} onClick={() => setTab('video')}>Hiệu quả theo video và thanh toán (tùy chọn)</Button>
        </div>
        {tab === 'hub' ? <MarketingDashboard /> : <VideoPerformance />}
      </div>
    </>
  )
}
