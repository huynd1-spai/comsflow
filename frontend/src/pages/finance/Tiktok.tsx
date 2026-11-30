import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Badge, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td, Button } from '../../components/ui'
import ManualDaysSection from '../../components/tiktok-manual'
import TiktokSettingsCard from '../../components/tiktok-settings'
import { ADS_SOURCE_LABEL, type TiktokReport, type TiktokTotal } from '../../components/tiktok-types'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct, fmtVnd, profitClass } from '../../lib/format'
import { MUTED, SERIES, STATUS } from '../../lib/chart'

type NumKey = Exclude<keyof TiktokTotal, never>
const METRICS: { key: NumKey; dayKey?: string; label: string; strong?: boolean; profit?: boolean; hint?: string }[] = [
  { key: 'gmv', label: 'GMV' },
  { key: 'gmvAfter', label: 'GMV sau hoàn' },
  { key: 'settle', label: 'Sẽ quyết toán' },
  { key: 'settleAfter', label: 'Sau hoàn (quyết toán)' },
  { key: 'adsRaw', label: 'ADS' },
  { key: 'adsTax', label: 'Thuế ADS' },
  { key: 'adsActual', label: 'ADS thực tế', strong: true },
  { key: 'taxFeeBase', label: 'Cơ sở phí TNDN' },
  { key: 'taxExtra', label: 'TNDN tăng thêm' },
  { key: 'cogs', label: 'Giá vốn' },
  { key: 'shirts', dayKey: 'shirts', label: 'TSP (số áo)' },
  { key: 'orders', dayKey: 'orderCount', label: 'Số đơn' },
  { key: 'profitPre', label: 'Lợi nhuận trước hoàn', profit: true },
  { key: 'profitAfter', label: 'Lợi nhuận (sau hoàn)', strong: true, profit: true },
  { key: 'profitAfterReserve', label: 'LN dự phòng thuế', profit: true },
]

const shortDate = (iso: string) => { const [, m, d] = iso.split('-'); return `${d}/${m}` }

export default function Tiktok() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['tiktok', 'report', from, to], queryFn: () => get<TiktokReport>('/pnl/tiktok', { date_from: from, date_to: to }) })
  const r = q.data
  const [allWarn, setAllWarn] = useState(false)
  const [allAudit, setAllAudit] = useState(false)

  const chart = r?.daily.map((d) => ({ date: shortDate(d.date), 'Lợi nhuận': Math.round(d.profitAfter), manual: d.source === 'manual' }))
  const warnings = r?.warnings ?? []
  const shownWarn = allWarn ? warnings : warnings.slice(0, 5)
  const audit = r ? [...r.audit].sort((a, b) => Number(b.unmatched) - Number(a.unmatched) || b.cogs - a.cogs) : []
  const shownAudit = allAudit ? audit : audit.slice(0, 30)
  const unmatchedCount = audit.filter((a) => a.unmatched).length

  return (
    <>
      <PageHeader title="P&L TikTok Shop" subtitle="Bản tạm tính từ file “Sẽ quyết toán”, ADS đã nhập và giả định hoàn hàng. Không phải lợi nhuận cuối cùng hay tiền đã về." />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {r && (
        <div className="space-y-6">
          <Notice tone={r.quality.ready ? 'info' : 'warning'}>
            <b>Bản tạm tính</b> cho {fmtDate(r.from)} → {fmtDate(r.to)}. {r.quality.ready ? 'Đủ điều kiện dữ liệu theo kiểm tra tự động, nhưng vẫn là ước tính (tỷ lệ hoàn, thuế, ADS phân bổ).' : 'Chưa đủ điều kiện để coi là kết quả chốt: xem các cảnh báo bên dưới.'}
          </Notice>

          {(warnings.length > 0 || r.quality.ads_missing || r.quality.missing_days > 0 || r.quality.cost_warnings > 0) && (
            <Card title="Chất lượng dữ liệu">
              <div className="mb-2 flex flex-wrap gap-2">
                {r.quality.missing_days > 0 && <Badge tone="amber">Thiếu {r.quality.missing_days} ngày</Badge>}
                {r.quality.ads_missing && <Badge tone="red">Chưa có ADS</Badge>}
                {r.quality.cost_warnings > 0 && <Badge tone="amber">{r.quality.cost_warnings} dòng cần rà soát giá vốn</Badge>}
                {r.manualDays.length > 0 && <Badge tone="blue">{r.manualDays.length} ngày nhập tay</Badge>}
              </div>
              {r.quality.ads_missing && (
                <div className="mb-2"><Notice tone="danger">Chưa có báo cáo ADS (VIDEO/LIVE) cho kỳ này nên ADS đang tính là 0 ₫. Đây là <b>chưa có dữ liệu</b>, không phải chi phí quảng cáo thực tế bằng 0, nên lợi nhuận bên dưới đang bị cao hơn thực tế. <Link to="/finance/imports" className="font-medium underline">Nhập file ADS</Link>.</Notice></div>
              )}
              {r.quality.cost_warnings > 0 && (
                <div className="mb-2"><Notice tone="warning">Có sản phẩm/SKU chưa có giá vốn hoặc cần xác nhận combo; phần này đang không được trừ giá vốn. <Link to="/finance/costs" className="font-medium underline">Mở Giá vốn &amp; SKU</Link>.</Notice></div>
              )}
              {warnings.length > 0 && (
                <ul className="list-disc space-y-1 pl-5 text-sm text-ink-700">{shownWarn.map((w, i) => <li key={i}>{w}</li>)}</ul>
              )}
              {warnings.length > 5 && <Button size="sm" variant="ghost" className="mt-2" onClick={() => setAllWarn((v) => !v)}>{allWarn ? 'Thu gọn' : `Xem thêm ${warnings.length - 5} cảnh báo`}</Button>}
            </Card>
          )}

          {r.daily.length === 0 ? (
            <Empty>Chưa có dữ liệu TikTok trong kỳ này. <Link to="/finance/imports" className="font-medium text-brand-600 underline">Nhập file “Sẽ quyết toán”</Link> hoặc bù ngày thiếu bằng nhập tay bên dưới.</Empty>
          ) : (
            <>
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                <Stat label="GMV" value={fmtVnd(r.total.gmv)} sub={`${fmtNum(r.total.orders)} đơn · ${fmtNum(r.total.shirts)} áo`} />
                <Stat label="Sẽ quyết toán" value={fmtVnd(r.total.settle)} sub={r.total.gmv ? `${fmtPct(r.total.settle / r.total.gmv)} GMV` : undefined} />
                <Stat label="Giá vốn" value={fmtVnd(r.total.cogs)} sub={r.total.gmv ? `${fmtPct(r.total.cogs / r.total.gmv)} GMV` : undefined} />
                <Stat label="ADS thực tế" value={fmtVnd(r.total.adsActual)} sub={r.quality.ads_missing ? 'Chưa có dữ liệu ADS' : r.total.gmv ? `${fmtPct(r.total.adsActual / r.total.gmv)} GMV` : undefined} tone={r.quality.ads_missing ? 'bad' : undefined} />
                <Stat label="Lợi nhuận thực tế (tạm tính)" value={fmtVnd(r.total.profitAfter)} tone={r.total.profitAfter >= 0 ? 'good' : 'bad'} sub="Sau hoàn dự kiến, sau ADS" />
                <Stat label="LN dự phòng thuế" value={fmtVnd(r.total.profitAfterReserve)} tone={r.total.profitAfterReserve >= 0 ? 'good' : 'bad'} sub={`Đã trừ TNDN tăng thêm ${fmtVnd(r.total.taxExtra)}`} />
              </div>

              <Card title="Lợi nhuận theo ngày (tạm tính)">
                <div className="h-64" role="img" aria-label="Biểu đồ lợi nhuận theo ngày">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chart}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="date" fontSize={11} interval="preserveStartEnd" />
                      <YAxis fontSize={11} width={48} tickFormatter={(v) => `${Math.round(Number(v) / 1_000_000)}tr`} />
                      <Tooltip formatter={(v) => fmtVnd(Number(v))} />
                      <ReferenceLine y={0} stroke={MUTED} />
                      <Bar dataKey="Lợi nhuận">{chart?.map((c, i) => <Cell key={i} fill={c['Lợi nhuận'] >= 0 ? SERIES[0] : STATUS.bad} fillOpacity={c.manual ? 0.55 : 1} />)}</Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                {r.manualDays.length > 0 && <p className="mt-1 text-xs text-ink-500">Cột nhạt là ngày nhập tay.</p>}
              </Card>

              <Card title="Bảng P&L theo ngày" padded={false}>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-ink-100 text-xs text-ink-500">
                        <th className="sticky left-0 z-10 min-w-[11rem] bg-white px-3 py-2 text-left font-medium">Chỉ tiêu</th>
                        {r.daily.map((d) => (
                          <th key={d.date} className="whitespace-nowrap px-3 py-2 text-right font-medium">
                            {fmtDate(d.date)}
                            {d.source === 'manual' && <div className="mt-0.5"><span title={d.sourceNote}><Badge tone="amber">Nhập tay</Badge></span></div>}
                          </th>
                        ))}
                        <th className="whitespace-nowrap bg-ink-50 px-3 py-2 text-right font-semibold text-ink-900">Tổng</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ink-100">
                      {METRICS.map((m) => (
                        <tr key={m.key} className={m.strong ? 'bg-ink-50/60 font-semibold' : ''}>
                          <td className="sticky left-0 z-10 whitespace-nowrap bg-white px-3 py-2 text-left">{m.label}</td>
                          {r.daily.map((d) => {
                            const v = Number((d as unknown as Record<string, number>)[m.dayKey ?? m.key] ?? 0)
                            return <td key={d.date} className={`num px-3 py-2 text-right ${m.profit ? profitClass(v) : ''}`}>{fmtNum(v)}</td>
                          })}
                          <td className={`num bg-ink-50 px-3 py-2 text-right font-semibold ${m.profit ? profitClass(r.total[m.key]) : ''}`}>{fmtNum(r.total[m.key])}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="px-4 py-2 text-xs text-ink-500">“Lợi nhuận (sau hoàn)” đã trừ giá vốn, ADS thực tế, chi phí vận hành và hoàn dự kiến. “LN dự phòng thuế” trừ thêm TNDN tăng thêm. Ngày nhập tay thay hoàn toàn dữ liệu tự động của ngày đó.</p>
              </Card>
            </>
          )}

          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="ADS đang được trừ">
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
                <dt className="text-ink-500">Nguồn</dt><dd>{ADS_SOURCE_LABEL[r.ads.source] ?? r.ads.source}</dd>
                <dt className="text-ink-500">Quỹ ADS của kỳ</dt><dd className="num">{r.ads.pool == null ? `Nhập tay: ${fmtVnd(Number(r.assumptions.adsTotal ?? 0))}` : fmtVnd(r.ads.pool)}</dd>
                <dt className="text-ink-500">Ngày có ADS</dt><dd className="num">{r.ads.covered_days.length} ngày</dd>
              </dl>
              {r.ads.periods.length > 0 ? (
                <div className="mt-3 rounded-lg border border-ink-100">
                  <Table head={[{ label: 'Loại' }, { label: 'Kỳ báo cáo' }, { label: 'Chi phí', right: true }, { label: 'Ghi chú' }]}>
                    {r.ads.periods.map((p, i) => (
                      <tr key={i}><Td>{p.kind === 'tiktokLiveRows' ? 'LIVE' : 'VIDEO'}</Td><Td className="whitespace-nowrap">{fmtDate(p.from)} → {fmtDate(p.to)}</Td><Td right>{fmtNum(p.spend)}</Td>
                        <Td>{p.prorated ? <Badge tone="amber">Chia theo ngày trong kỳ xem</Badge> : ''}</Td></tr>
                    ))}
                  </Table>
                </div>
              ) : r.ads.source !== 'manual' && <div className="mt-3"><Notice tone="warning">Chưa có kỳ ADS nào phủ kỳ đang xem: ADS không được trừ (0 ₫ ở đây nghĩa là thiếu dữ liệu).</Notice></div>}
              <p className="mt-2 text-xs text-ink-500">ADS LIVE chỉ có kỳ xuất, không có chi phí từng ngày: được chia theo kỳ rồi phân bổ cho các ngày theo cách bạn chọn ở phần giả định.</p>
            </Card>

            <Card title={`Kiểm toán giá vốn theo nhóm${unmatchedCount ? ` (${unmatchedCount} chưa khớp)` : ''}`} padded={false}>
              {audit.length === 0 ? <div className="p-4"><Empty>Chưa có dòng giá vốn.</Empty></div> : (
                <>
                  {unmatchedCount > 0 && <div className="p-3"><Notice tone="danger">{unmatchedCount} nhóm chưa khớp giá vốn nên đang tính giá vốn = 0 ₫. <Link to="/finance/costs" className="font-medium underline">Bổ sung giá vốn</Link>.</Notice></div>}
                  <Table head={[{ label: 'Nhóm' }, { label: 'Khóa giá vốn' }, { label: 'Đơn giá', right: true }, { label: 'Dòng', right: true }, { label: 'Áo', right: true }, { label: 'Giá vốn', right: true }, { label: 'GMV', right: true }]}>
                    {shownAudit.map((a, i) => (
                      <tr key={i} className={a.unmatched ? 'bg-rose-50' : ''}>
                        <Td>{a.family ?? '—'}</Td>
                        <Td>{a.costKey ?? '—'}{a.unmatched && <> <Badge tone="red">Chưa khớp</Badge></>}</Td>
                        <Td right>{a.unitCost == null ? '—' : fmtNum(a.unitCost)}</Td><Td right>{fmtNum(a.rows)}</Td><Td right>{fmtNum(a.shirts)}</Td><Td right>{fmtNum(a.cogs)}</Td><Td right>{fmtNum(a.gmv)}</Td>
                      </tr>
                    ))}
                  </Table>
                  {audit.length > 30 && <div className="p-2"><Button size="sm" variant="ghost" onClick={() => setAllAudit((v) => !v)}>{allAudit ? 'Thu gọn' : `Xem tất cả ${audit.length} nhóm`}</Button></div>}
                </>
              )}
            </Card>
          </div>

          <ManualDaysSection missing={r.missing_days} />
        </div>
      )}
      <div className="mt-5"><TiktokSettingsCard /></div>
    </>
  )
}
