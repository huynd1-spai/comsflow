import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import ShopeeSettingsCard from '../../components/shopee-settings'
import type { ShopeeReport } from '../../components/shopee-types'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct, fmtVnd, profitClass } from '../../lib/format'

export default function Shopee() {
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['shopee', 'report', from, to], queryFn: () => get<ShopeeReport>('/pnl/shopee', { date_from: from, date_to: to }) })
  const r = q.data
  const [allOrders, setAllOrders] = useState(false)
  const [allMissing, setAllMissing] = useState(false)

  const ql = r?.quality
  const adsNotSubtracted = !!ql && !ql.adsComplete

  return (
    <>
      <PageHeader title="P&L Shopee" subtitle="Bản tạm tính từ file Order.all và báo cáo ADS. Phí sàn lấy từ file; không phải tiền đã về ví." />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {r && ql && (
        <div className="space-y-6">
          {adsNotSubtracted && (
            <Notice tone="danger">
              <b>ADS chưa được trừ vào lợi nhuận.</b>{' '}
              {ql.adsOverlapping
                ? 'Các báo cáo ADS Shopee bị chồng kỳ nên hệ thống không tự trừ để tránh tính hai lần.'
                : 'Chưa có báo cáo ADS (đã xác nhận kỳ) phủ đủ mọi ngày trong kỳ đang xem. Hệ thống chỉ trừ ADS khi các báo cáo phủ liền mạch và không chồng nhau.'}{' '}
              ADS hiển thị 0 ₫ ở đây nghĩa là <b>thiếu dữ liệu</b>, không phải chi phí quảng cáo thực tế bằng 0, nên lợi nhuận đang cao hơn thực tế. <Link to="/finance/imports" className="font-medium underline">Nhập/ sửa báo cáo ADS</Link>.
            </Notice>
          )}

          <Card title="Chất lượng dữ liệu">
            <div className="mb-3 flex flex-wrap gap-2">
              {ql.adsComplete ? <Badge tone="green">ADS phủ đủ kỳ</Badge> : <Badge tone="red">ADS chưa trừ</Badge>}
              {ql.adsOverlapping && <Badge tone="red">ADS chồng kỳ</Badge>}
              {ql.missingCostLines > 0 && <Badge tone="amber">{fmtNum(ql.missingCostLines)} dòng thiếu giá vốn</Badge>}
              {ql.suspiciousBundle > 0 && <Badge tone="amber">{fmtNum(ql.suspiciousBundle)} dòng nghi combo</Badge>}
              <Badge tone="gray">{fmtNum(ql.validOrders)} đơn hợp lệ · {fmtNum(ql.canceledOrders)} đơn hủy · {fmtNum(ql.returnOrders)} đơn có hoàn</Badge>
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <div>
                <div className="mb-1 text-sm font-medium">Các kỳ ADS đã nhập nằm trong kỳ xem</div>
                {ql.adsPeriods.length === 0 ? <div className="text-sm text-ink-500">Chưa có kỳ ADS nào nằm gọn trong kỳ đang xem.</div> : (
                  <div className="rounded-lg border border-ink-100"><Table head={[{ label: 'Kỳ ADS' }, { label: 'Dòng', right: true }, { label: 'Chi phí', right: true }]}>
                    {ql.adsPeriods.map((p, i) => <tr key={i}><Td className="whitespace-nowrap">{fmtDate(p.from)} → {fmtDate(p.to)}</Td><Td right>{fmtNum(p.rows)}</Td><Td right>{fmtNum(p.spend)}</Td></tr>)}
                  </Table></div>
                )}
              </div>
              <div>
                <div className="mb-1 text-sm font-medium">Ngày chưa có ADS phủ ({ql.missingDates.length})</div>
                {ql.missingDates.length === 0 ? <div className="text-sm text-ink-500">Không có.</div> : (
                  <div className="flex max-h-32 flex-wrap gap-1 overflow-y-auto">{ql.missingDates.map((d) => <span key={d} className="rounded bg-amber-50 px-1.5 py-0.5 text-xs text-amber-900">{fmtDate(d)}</span>)}</div>
                )}
              </div>
            </div>
            {r.warnings.length > 0 && (
              <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink-700">{r.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
            )}
            <p className="mt-2 text-xs text-ink-500">Giá vốn hoặc combo chưa xác nhận làm lợi nhuận bị cao hơn thực tế. <Link to="/finance/costs" className="font-medium underline">Bổ sung giá vốn</Link>.</p>
          </Card>

          {ql.missingCostDetails.length > 0 && (
            <Card title={`Dòng thiếu giá vốn (${ql.missingCostLines})`} padded={false}>
              <Table head={[{ label: 'Đơn' }, { label: 'Ngày' }, { label: 'Sản phẩm' }, { label: 'Phân loại' }, { label: 'Mã' }, { label: 'SL', right: true }, { label: 'Lý do' }]}>
                {(allMissing ? ql.missingCostDetails : ql.missingCostDetails.slice(0, 15)).map((d, i) => (
                  <tr key={i}><Td className="whitespace-nowrap">{d.order}</Td><Td className="whitespace-nowrap">{fmtDate(d.date)}</Td><Td className="max-w-[18rem] truncate" >{d.title}</Td><Td>{d.variation || d.sellerSku}</Td><Td>{d.code}{d.comboSuspected && <> <Badge tone="amber">nghi combo</Badge></>}</Td><Td right>{fmtNum(d.qty)}</Td><Td>{d.reason}</Td></tr>
                ))}
              </Table>
              {ql.missingCostDetails.length > 15 && <div className="p-2"><Button size="sm" variant="ghost" onClick={() => setAllMissing((v) => !v)}>{allMissing ? 'Thu gọn' : `Xem ${ql.missingCostDetails.length} dòng`}</Button></div>}
              {ql.missingCostLines > ql.missingCostDetails.length && <p className="px-4 pb-3 text-xs text-ink-500">Chỉ hiển thị {ql.missingCostDetails.length}/{ql.missingCostLines} dòng đầu.</p>}
            </Card>
          )}

          {ql.comboReviewDetails.length > 0 && (
            <Card title={`Cần rà soát combo/set (${ql.suspiciousBundle})`} padded={false}>
              <Notice tone="warning">Tên sản phẩm có dấu hiệu set/combo nhưng chưa đọc được số món; giá vốn có thể thiếu.</Notice>
              <Table head={[{ label: 'Đơn' }, { label: 'Ngày' }, { label: 'Sản phẩm' }, { label: 'Phân loại' }, { label: 'Mã' }, { label: 'SL', right: true }, { label: 'Hệ số', right: true }]}>
                {ql.comboReviewDetails.map((d, i) => <tr key={i}><Td className="whitespace-nowrap">{d.order}</Td><Td className="whitespace-nowrap">{fmtDate(d.date)}</Td><Td className="max-w-[18rem] truncate">{d.title}</Td><Td>{d.variation}</Td><Td>{d.code}</Td><Td right>{fmtNum(d.qty)}</Td><Td right>{fmtNum(d.mult)}</Td></tr>)}
              </Table>
            </Card>
          )}

          {r.daily.length === 0 ? (
            <Empty>Chưa có đơn Shopee trong kỳ này. <Link to="/finance/imports" className="font-medium text-brand-600 underline">Nhập file Order.all</Link>.</Empty>
          ) : (
            <>
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Stat label="GMV" value={fmtVnd(r.total.gmv)} sub={`${fmtNum(r.total.orders)} đơn`} />
                <Stat label="Phí sàn" value={fmtVnd(r.total.fees)} sub={r.total.gmv ? `${fmtPct(r.total.fees / r.total.gmv)} GMV` : undefined} />
                <Stat label="Hoàn dự phòng" value={fmtVnd(r.total.returnReserve)} />
                <Stat label="Agency" value={fmtVnd(r.total.agency)} />
                <Stat label="Giá vốn" value={fmtVnd(r.total.cogs)} sub={ql.missingCostLines ? `Thiếu ${ql.missingCostLines} dòng giá vốn` : undefined} tone={ql.missingCostLines ? 'bad' : undefined} />
                <Stat label="ADS" value={adsNotSubtracted ? 'Chưa trừ' : fmtVnd(r.total.adsActual)} sub={adsNotSubtracted ? 'Thiếu/chồng kỳ ADS, không phải 0 ₫ thật' : `Đã gồm thuế ${fmtVnd(r.total.adsVat)}`} tone={adsNotSubtracted ? 'bad' : undefined} />
                <Stat label="Lợi nhuận (tạm tính)" value={fmtVnd(r.total.profitAfter)} tone={r.total.profitAfter >= 0 ? 'good' : 'bad'} sub={adsNotSubtracted ? 'Chưa trừ ADS' : 'Sau hoàn dự phòng và ADS'} />
                <Stat label="Còn lại sau phí và hoàn (ước tính)" value={fmtVnd(r.total.settle)} sub="GMV − phí − hoàn − agency" />
              </div>

              <Card title="P&L theo ngày" padded={false}>
                <Table paginate unit="ngày" pageParam="p105" head={[{ label: 'Ngày' }, { label: 'Đơn', right: true }, { label: 'GMV', right: true }, { label: 'Phí sàn', right: true }, { label: 'Hoàn dự phòng', right: true }, { label: 'Agency', right: true }, { label: 'Giá vốn', right: true }, { label: 'ADS', right: true }, { label: 'Lợi nhuận', right: true }]}>
                  {r.daily.map((d) => (
                    <tr key={d.date}>
                      <Td className="whitespace-nowrap">{fmtDate(d.date)}</Td><Td right>{fmtNum(d.orders)}</Td><Td right>{fmtNum(d.gmv)}</Td><Td right>{fmtNum(d.fees)}</Td><Td right>{fmtNum(d.returnReserve)}</Td>
                      <Td right>{fmtNum(d.agency)}</Td><Td right>{fmtNum(d.cogs)}</Td><Td right>{adsNotSubtracted ? '—' : fmtNum(d.ads)}</Td><Td right className={`font-medium ${profitClass(d.profit)}`}>{fmtNum(d.profit)}</Td>
                    </tr>
                  ))}
                  <tr className="bg-ink-50 font-semibold">
                    <Td>Tổng</Td><Td right>{fmtNum(r.total.orders)}</Td><Td right>{fmtNum(r.total.gmv)}</Td><Td right>{fmtNum(r.total.fees)}</Td><Td right>{fmtNum(r.total.returnReserve)}</Td>
                    <Td right>{fmtNum(r.total.agency)}</Td><Td right>{fmtNum(r.total.cogs)}</Td><Td right>{adsNotSubtracted ? '—' : fmtNum(r.total.adsActual)}</Td><Td right className={profitClass(r.total.profitAfter)}>{fmtNum(r.total.profitAfter)}</Td>
                  </tr>
                </Table>
              </Card>

              <Card title="Theo mã sản phẩm" padded={false}>
                {r.codes.length === 0 ? <div className="p-4"><Empty>Chưa có mã sản phẩm.</Empty></div> : (
                  <Table paginate unit="mã" pageParam="p121" head={[{ label: 'Mã' }, { label: 'Đơn', right: true }, { label: 'GMV', right: true }, { label: 'Phí sàn', right: true }, { label: 'Agency', right: true }, { label: 'Giá vốn', right: true }, { label: 'ADS', right: true }, { label: 'Lợi nhuận', right: true }, { label: 'Biên LN', right: true }]}>
                    {r.codes.map((c) => (
                      <tr key={c.code}>
                        <Td className="font-medium">{c.code === 'UNKNOWN' ? 'Chưa nhận diện' : c.code === 'MIXED' ? 'Nhiều mã trong đơn' : c.code}</Td>
                        <Td right>{fmtNum(c.orders)}</Td><Td right>{fmtNum(c.gmv)}</Td><Td right>{fmtNum(c.fees)}</Td><Td right>{fmtNum(c.agency)}</Td><Td right>{fmtNum(c.cogs)}</Td>
                        <Td right>{adsNotSubtracted ? '—' : fmtNum(c.ads)}</Td><Td right className={`font-medium ${profitClass(c.profit)}`}>{fmtNum(c.profit)}</Td><Td right>{c.gmv ? fmtPct(c.profit / c.gmv) : '—'}</Td>
                      </tr>
                    ))}
                  </Table>
                )}
              </Card>

              <Card title="Đơn hàng" padded={false}>
                <Table head={[{ label: 'Ngày' }, { label: 'Mã đơn' }, { label: 'Trạng thái' }, { label: 'Mã SP' }, { label: 'SL', right: true }, { label: 'GMV', right: true }, { label: 'Phí sàn', right: true }, { label: 'Giá vốn', right: true }, { label: 'ADS', right: true }, { label: 'Lợi nhuận', right: true }]}>
                  {(allOrders ? r.orders : r.orders.slice(0, 50)).map((o) => (
                    <tr key={o.order}>
                      <Td className="whitespace-nowrap">{fmtDate(o.date)}</Td>
                      <Td className="whitespace-nowrap">{o.order}{o.missingCost > 0 && <> <Badge tone="amber">thiếu giá vốn</Badge></>}{o.returnFlagUnquantified && <> <Badge tone="amber">hoàn chưa rõ SL</Badge></>}</Td>
                      <Td>{o.status}</Td><Td>{o.code}</Td><Td right>{fmtNum(o.qty)}</Td><Td right>{fmtNum(o.gmv)}</Td><Td right>{fmtNum(o.fees)}</Td><Td right>{fmtNum(o.cogs)}</Td>
                      <Td right>{adsNotSubtracted ? '—' : fmtNum(o.ads)}</Td><Td right className={profitClass(o.profit)}>{fmtNum(o.profit)}</Td>
                    </tr>
                  ))}
                </Table>
                <div className="flex flex-wrap items-center gap-3 p-3 text-xs text-ink-500">
                  {r.orders_truncated && <span>Chỉ hiển thị {fmtNum(r.orders.length)}/{fmtNum(r.orders_truncated)} đơn đầu tiên (tổng và bảng theo ngày vẫn tính đủ mọi đơn).</span>}
                  {r.orders.length > 50 && <Button size="sm" variant="ghost" onClick={() => setAllOrders((v) => !v)}>{allOrders ? 'Thu gọn' : `Xem ${fmtNum(r.orders.length)} đơn`}</Button>}
                </div>
              </Card>
            </>
          )}
        </div>
      )}
      <div className="mt-5"><ShopeeSettingsCard /></div>
    </>
  )
}
