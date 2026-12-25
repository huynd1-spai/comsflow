import { Banknote, Megaphone, Package, TrendingUp } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { ChannelBadge, Card, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td, Badge } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtNum, fmtPct, fmtVnd, profitClass } from '../../lib/format'
import type { Overview } from '../../lib/types'
import { SERIES } from '../../lib/chart'

export default function OverviewPage() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['overview', from, to], queryFn: () => get<Overview>('/pnl/overview', { date_from: from, date_to: to }) })
  const ov = q.data

  const chart = ov?.channels.map((c) => ({
    name: c.channel === 'tiktok' ? 'TikTok' : c.channel === 'shopee' ? 'Shopee' : 'Bán lẻ',
    'Lợi nhuận': Math.round(c.profit), 'Giá vốn': Math.round(c.cogs), ADS: Math.round(c.ads), 'Chi phí bổ sung': Math.round(c.additional_expense),
  }))
  const t = ov?.total

  return (
    <>
      <PageHeader title="Tổng quan" subtitle="So sánh ba kênh theo kỳ đang chọn. Số tạm tính, chưa phải tiền đã về tài khoản." />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {ov && t && (
        <div className="space-y-6">
          {!ov.all_ready && (
            <Notice tone="warning">
              Một số kênh còn thiếu dữ liệu hoặc giá vốn nên lợi nhuận chưa phải kết quả chốt.{' '}
              <Link to="/finance/alerts" className="font-medium underline">Xem cảnh báo</Link>
            </Notice>
          )}
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="GMV / Doanh thu" icon={Banknote} info="Doanh thu của ba kênh trong kỳ, đơn vị đồng. TikTok và Shopee theo file đã nhập, bán lẻ theo đơn Hoàn thành." value={fmtVnd(t.gmv)} sub={`${fmtNum(t.orders)} đơn`} />
            <Stat label="Giá vốn" icon={Package} info="Tổng giá vốn của hàng đã tính doanh thu, theo bảng giá vốn. Đơn vị đồng." value={fmtVnd(t.cogs)} sub={t.gmv ? `${fmtPct(t.cogs / t.gmv)} GMV` : undefined} />
            <Stat label="ADS + chi phí bổ sung" icon={Megaphone} info="Chi phí quảng cáo cộng định phí và biến phí đã duyệt được phân bổ cho kỳ. Đơn vị đồng." value={fmtVnd(t.ads + t.additional_expense)} sub={`ADS ${fmtVnd(t.ads)}`} />
            <Stat label="Lợi nhuận điều chỉnh" icon={TrendingUp} info="Lợi nhuận sau giá vốn, phí, quảng cáo và chi phí bổ sung. Là số tạm tính khi còn kênh thiếu dữ liệu." value={fmtVnd(t.profit)} tone={t.profit >= 0 ? 'good' : 'bad'} sub={t.gmv ? `${fmtPct(t.profit / t.gmv)} GMV` : undefined} />
          </div>
          <Card title="So sánh kênh" padded={false}>
            <Table head={[{ label: 'Kênh' }, { label: 'Trạng thái' }, { label: 'GMV', right: true }, { label: 'Giá vốn', right: true }, { label: 'ADS', right: true }, { label: 'Phí/vận hành', right: true }, { label: 'LN gốc', right: true }, { label: 'Chi phí bổ sung', right: true }, { label: 'LN điều chỉnh', right: true }]}>
              {ov.channels.map((c) => (
                <tr key={c.channel}>
                  <Td><ChannelBadge channel={c.channel} /></Td>
                  <Td>{c.ready ? <Badge tone="green">Đủ dữ liệu</Badge> : <Badge tone="amber" >Thiếu dữ liệu</Badge>}</Td>
                  <Td right>{fmtNum(c.gmv)}</Td><Td right>{fmtNum(c.cogs)}</Td><Td right>{fmtNum(c.ads)}</Td>
                  <Td right>{fmtNum(c.fees + c.other_direct)}</Td><Td right>{fmtNum(c.profit_base)}</Td><Td right>{fmtNum(c.additional_expense)}</Td>
                  <Td right className={`font-semibold ${profitClass(c.profit)}`}>{fmtNum(c.profit)}</Td>
                </tr>
              ))}
              <tr className="bg-ink-50 font-semibold">
                <Td>Tổng</Td><Td /><Td right>{fmtNum(t.gmv)}</Td><Td right>{fmtNum(t.cogs)}</Td><Td right>{fmtNum(t.ads)}</Td>
                <Td right>{fmtNum(t.fees + t.other_direct)}</Td><Td right>{fmtNum(t.profit_base)}</Td><Td right>{fmtNum(t.additional_expense)}</Td>
                <Td right className={profitClass(t.profit)}>{fmtNum(t.profit)}</Td>
              </tr>
            </Table>
          </Card>
          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="Cơ cấu theo kênh (VND)">
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chart}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="name" /><YAxis tickFormatter={(v) => `${Math.round(v / 1_000_000)}tr`} /><Tooltip formatter={(v) => fmtVnd(Number(v))} /><Legend />
                    <Bar dataKey="Lợi nhuận" fill={SERIES[0]} radius={[4, 4, 0, 0]} /><Bar dataKey="Giá vốn" fill={SERIES[1]} radius={[4, 4, 0, 0]} /><Bar dataKey="ADS" fill={SERIES[2]} radius={[4, 4, 0, 0]} /><Bar dataKey="Chi phí bổ sung" fill={SERIES[3]} radius={[4, 4, 0, 0]} /></BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Cảnh báo theo kênh">
              <ul className="space-y-2 text-sm">
                {ov.channels.flatMap((c) => c.warnings.map((w) => ({ c: c.channel, w }))).slice(0, 8).map((x, i) => (
                  <li key={i} className="flex items-start gap-2"><ChannelBadge channel={x.c} /><span className="text-ink-700">{x.w}</span></li>
                ))}
                {ov.expense_allocation.unmatched.slice(0, 4).map((u, i) => (
                  <li key={`u${i}`} className="flex items-start gap-2"><Badge tone="amber">Chi phí</Badge><span className="text-ink-700">{u.name}: {u.reason ?? 'thiếu căn cứ phân bổ'}</span></li>
                ))}
                {ov.channels.every((c) => c.warnings.length === 0) && ov.expense_allocation.unmatched.length === 0 && <li className="text-ink-500">Không có cảnh báo trong kỳ.</li>}
              </ul>
            </Card>
          </div>
        </div>
      )}
    </>
  )
}
