import { useQuery } from '@tanstack/react-query'

import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { GMV_MODES, SOURCE_LABEL, batchLabel, sampleTone, shortVnd, type HubOverview } from './marketing-ref-model'
import { Badge, Card, Empty, ErrorBox, Notice, Spinner, Stat, Table, Td, Copyable } from './ui'
import { SERIES } from '../lib/chart'
import { useKept } from '../lib/kept'

export function MarketingDashboard() {
  const [batch, setBatch] = useKept('MarketingDashboard.batch', '')
  const [mode, setMode] = useKept('MarketingDashboard.mode', 'historical')
  const q = useQuery({ queryKey: ['marketing', 'hub-overview', batch, mode], queryFn: () => get<HubOverview>('/marketing/affiliate/overview', { batch_id: batch, mode }) })
  const d = q.data
  const a = d?.affiliate
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="field block"><span>Báo cáo Affiliate</span><select value={batch} onChange={(e) => setBatch(e.target.value)}><option value="">Kỳ mới nhất</option>{(d?.batches ?? []).map((b) => <option key={b.id} value={b.id}>{batchLabel(b)}</option>)}</select></label>
        <label className="field block"><span>Cách phân loại GMV</span><select value={mode} onChange={(e) => setMode(e.target.value)}>{GMV_MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}</select></label>
      </div>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Tổng KOC đang quản lý" value={fmtNum(d.counts.kocs)} sub={<Link to="/marketing/kocs" className="underline">Danh sách KOC</Link>} />
            <Stat label="KOC Shop booking" value={fmtNum(d.counts.shop)} />
            <Stat label="KOC Agency booking" value={fmtNum(d.counts.agency)} />
            <Stat label="Đơn hàng mẫu" value={fmtNum(d.counts.sample_orders)} sub="Không tính đơn đã hủy" />
            <Stat label="GMV Affiliate" value={a ? fmtVnd(a.gmv) : 'Chưa có'} sub={a ? 'Theo báo cáo TikTok, không phải lợi nhuận' : 'Chưa nhập báo cáo'} />
            <Stat label="Đơn Affiliate" value={a ? fmtNum(a.orders) : 'Chưa có'} />
            <Stat label="KOC khớp GMV" value={a ? fmtNum(a.matched_kocs) : 'Chưa có'} sub="Trong kỳ báo cáo đang chọn" />
            <Stat label="Kỳ báo cáo đến" value={d.batch ? fmtDate(d.batch.end_date) : 'Chưa có'} sub={d.batch?.filename} />
          </div>
          {!d.batch && <Notice tone="info">Chưa có báo cáo Creator List. <Link to="/marketing/datacenter" className="font-medium underline">Nhập ở TikTok Data Center</Link> để xem GMV Affiliate.</Notice>}
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="GMV Affiliate theo nguồn booking" actions={<Link to="/marketing/comparison" className="text-sm text-brand-700 underline">So sánh chi tiết</Link>}>
              {d.groups.length === 0 ? <Empty>Chưa có báo cáo GMV.</Empty> : (
                <div className="h-60" role="img" aria-label="Biểu đồ GMV theo bốn nhóm"><ResponsiveContainer width="100%" height="100%"><BarChart data={d.groups.map((g) => ({ name: g.label, GMV: g.gmv }))} layout="vertical"><CartesianGrid strokeDasharray="3 3" horizontal={false} /><XAxis type="number" tickFormatter={(v) => shortVnd(Number(v))} /><YAxis type="category" dataKey="name" width={120} tick={{ fontSize: 11 }} /><Tooltip formatter={(v) => fmtVnd(Number(v))} /><Bar dataKey="GMV" fill={SERIES[0]} /></BarChart></ResponsiveContainer></div>
              )}
            </Card>
            <Card title="Top KOC theo GMV Affiliate" padded={false} actions={<Link to="/marketing/matching" className="text-sm text-brand-700 underline">Đối soát</Link>}>
              {d.top.length === 0 ? <div className="p-4"><Empty>Chưa có KOC đã khớp GMV.</Empty></div> : (
                <Table head={[{ label: 'KOC' }, { label: 'Nhóm' }, { label: 'GMV', right: true }, { label: 'Đơn', right: true }]}>
                  {d.top.map((r) => <tr key={r.koc_id}><Td><Link to={`/marketing/kocs/${r.koc_id}`} className="text-brand-700 hover:underline">{r.name}</Link><div className="text-xs text-ink-500">@{r.username}</div></Td><Td>{SOURCE_LABEL[r.group]}</Td><Td right>{fmtNum(r.gmv)}</Td><Td right>{fmtNum(r.orders)}</Td></tr>)}
                </Table>
              )}
            </Card>
            <Card title="Đơn mẫu mới nhất" padded={false} actions={<Link to="/marketing/samples" className="text-sm text-brand-700 underline">Tất cả đơn</Link>}>
              {d.recent_samples.length === 0 ? <div className="p-4"><Empty>Chưa có đơn mẫu.</Empty></div> : (
                <Table head={[{ label: 'Mã đơn' }, { label: 'KOC' }, { label: 'Vận đơn' }, { label: 'Trạng thái' }]}>
                  {d.recent_samples.map((s) => <tr key={s.id}><Td><Copyable value={s.code} label="mã đơn mẫu">{s.code}</Copyable></Td><Td>{s.koc_name}</Td><Td>{s.tracking || '—'}</Td><Td><Badge tone={sampleTone(s.status)}>{s.status}</Badge></Td></tr>)}
                </Table>
              )}
            </Card>
            <Card title="Chất lượng dữ liệu">
              <ul className="list-disc space-y-1.5 pl-5 text-sm">
                <li>{d.batch ? <><Link to="/marketing/matching" className="font-medium text-brand-700 underline">{fmtNum(d.quality.unmatched)} tài khoản trong báo cáo chưa đối soát</Link></> : 'Chờ báo cáo Creator List đầu tiên.'}</li>
                <li>{d.quality.overlaps.length ? `Báo cáo chồng lấn kỳ: ${d.quality.overlaps.map(batchLabel).join('; ')} (không cộng dồn).` : 'Không có báo cáo chồng lấn với kỳ đang chọn.'}</li>
                <li>{d.quality.samples_missing_cost ? `${fmtNum(d.quality.samples_missing_cost)} đơn mẫu còn dòng chưa có giá vốn.` : 'Không có đơn mẫu thiếu giá vốn.'}</li>
                <li>KOC không xác định được nguồn booking nằm ở "Chưa phân bổ"; file TikTok không tự tạo hồ sơ KOC.</li>
              </ul>
              <p className="mt-2 text-xs text-ink-500">{d.note}</p>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
