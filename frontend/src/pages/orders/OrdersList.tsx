import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Download, Search } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { OrderDetailModal } from '../../components/orders-detail'
import {
  CHANNEL_NAME, ORDER_CHANNELS, STATUS_ORDER, STATUS_NAME, ordersListToCsv,
  type OrderChannel, type OrdersPage, type UnifiedOrder,
} from '../../components/orders-model'
import { OrderChannelBadge, OrderStatusBadge } from '../../components/orders-parts'
import { downloadText } from '../../components/retail-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

const PAGE_SIZE = 50

export default function OrdersList() {
  const { from, to } = usePeriod()
  const [params] = useSearchParams()
  const [channels, setChannels] = useState<OrderChannel[]>(() => params.get('channel')?.split(',').filter((c): c is OrderChannel => (ORDER_CHANNELS as string[]).includes(c)) ?? [])
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  const [pageState, setPageState] = useState({ key: '', offset: 0 })
  const [detail, setDetail] = useState<UnifiedOrder | null>(null)

  useEffect(() => {
    const t = window.setTimeout(() => setQ(search.trim()), 300)
    return () => window.clearTimeout(t)
  }, [search])

  const channelParam = channels.join(',')
  // Any change of period / filter returns to the first page.
  const filterKey = [from, to, channelParam, status, q].join('|')
  const offset = pageState.key === filterKey ? pageState.offset : 0

  const list = useQuery({
    queryKey: ['orders', 'list', from, to, channelParam, status, q, offset],
    queryFn: () => get<OrdersPage>('/orders', { date_from: from, date_to: to, channel: channelParam || undefined, status: status || undefined, q: q || undefined, limit: PAGE_SIZE, offset }),
    placeholderData: keepPreviousData,
  })
  const data = list.data
  const items = data?.items ?? []
  const total = data?.total ?? 0
  const filtered = !!(channelParam || status || q)

  const toggle = (c: OrderChannel) => setChannels((cur) => (cur.includes(c) ? cur.filter((x) => x !== c) : [...cur, c]))
  const go = (o: number) => setPageState({ key: filterKey, offset: o })

  return (
    <>
      <PageHeader
        title="Danh sách đơn"
        subtitle={`Gộp đơn TikTok, Shopee, bán lẻ, sỉ và nội bộ trong kỳ ${fmtDate(from)} – ${fmtDate(to)}. Bấm vào một dòng để xem chi tiết.`}
        actions={(
          <Button variant="secondary" disabled={!items.length} onClick={() => downloadText(`don-hang_${from}_${to}_trang-${offset / PAGE_SIZE + 1}.csv`, ordersListToCsv(items))}>
            <Download className="h-4 w-4" />Xuất CSV trang này
          </Button>
        )}
      />

      <div className="space-y-4">
        <section aria-label="Tổng hợp theo bộ lọc" className="grid grid-cols-2 gap-3">
          <Stat label="Số đơn khớp bộ lọc" value={fmtNum(total)} sub={filtered ? 'Đang lọc' : 'Cả kỳ, mọi kênh'} />
          <Stat label="Doanh thu bộ lọc" value={fmtVnd(data?.total_revenue)} sub="Toàn bộ đơn khớp (mọi trang), không gồm Nháp, Đã hủy, Hoàn/trả" />
        </section>

        <Card>
          <div className="space-y-3">
            <div>
              <div id="channel-filter-label" className="mb-1 text-xs font-medium text-ink-500">Kênh (chọn nhiều)</div>
              <div role="group" aria-labelledby="channel-filter-label" className="flex flex-wrap gap-2">
                <button
                  type="button" aria-pressed={channels.length === 0} onClick={() => setChannels([])}
                  className={`rounded-full border px-3 py-1 text-sm ${channels.length === 0 ? 'border-brand-500 bg-brand-50 font-medium text-brand-700' : 'border-ink-100 bg-white text-ink-700 hover:bg-ink-50'}`}
                >Tất cả</button>
                {ORDER_CHANNELS.map((c) => (
                  <button
                    key={c} type="button" aria-pressed={channels.includes(c)} onClick={() => toggle(c)}
                    className={`rounded-full border px-3 py-1 text-sm ${channels.includes(c) ? 'border-brand-500 bg-brand-50 font-medium text-brand-700' : 'border-ink-100 bg-white text-ink-700 hover:bg-ink-50'}`}
                  >{CHANNEL_NAME[c]}</button>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <label className="field block min-w-[12rem] flex-1">
                <span>Tìm theo số đơn, khách hàng, mã sản phẩm</span>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden />
                  <input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="VD: MIU25 hoặc mã đơn…" />
                </div>
              </label>
              <label className="field block w-full sm:w-48">
                <span>Trạng thái</span>
                <select value={status} onChange={(e) => setStatus(e.target.value)}>
                  <option value="">Tất cả</option>
                  {STATUS_ORDER.map((s) => <option key={s} value={s}>{STATUS_NAME[s]}</option>)}
                </select>
              </label>
            </div>
          </div>
        </Card>

        <Card padded={false}>
          <div className="p-4">
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {data && items.length === 0 && (
              <Empty>{filtered ? 'Không có đơn nào khớp bộ lọc trong kỳ này.' : 'Chưa có đơn nào trong kỳ này. Hãy nhập file đơn TikTok/Shopee hoặc tạo đơn bán lẻ, sỉ, nội bộ.'}</Empty>
            )}
            {items.length > 0 && (
              <div className={list.isPlaceholderData ? 'opacity-60 transition' : 'transition'} aria-busy={list.isPlaceholderData}>
                <Table head={[{ label: 'Ngày' }, { label: 'Số đơn' }, { label: 'Kênh' }, { label: 'Khách hàng' }, { label: 'SL', right: true }, { label: 'Doanh thu', right: true }, { label: 'Trạng thái' }, { label: 'Nguồn' }, { label: 'Mã sản phẩm' }]}>
                  {items.map((o) => {
                    const dim = ['cancelled', 'draft', 'returned'].includes(o.status) ? 'text-ink-500' : ''
                    return (
                      <tr key={`${o.channel}:${o.ref}`} className="cursor-pointer hover:bg-ink-50" onClick={() => setDetail(o)}>
                        <Td className="whitespace-nowrap">{fmtDate(o.date)}</Td>
                        <Td className="whitespace-nowrap font-medium">
                          <button type="button" className="text-left text-brand-700 underline-offset-2 hover:underline" aria-label={`Xem chi tiết đơn ${o.number}`} onClick={(e) => { e.stopPropagation(); setDetail(o) }}>{o.number}</button>
                        </Td>
                        <Td><OrderChannelBadge channel={o.channel} /></Td>
                        <Td className="max-w-[14rem] truncate">{o.customer || '—'}</Td>
                        <Td right className={dim}>{fmtNum(o.qty)}</Td>
                        <Td right className={dim}>{fmtNum(o.revenue)}</Td>
                        <Td>
                          <div className="flex flex-wrap items-center gap-1">
                            <OrderStatusBadge status={o.status} label={o.status_label} />
                            {o.status_text && o.status_text !== o.status_label && <span className="text-xs text-ink-500">{o.status_text}</span>}
                          </div>
                        </Td>
                        <Td className="whitespace-nowrap">{o.source === 'imported' ? <Badge tone="blue">File nhập</Badge> : <Badge tone="green">Trong ERP</Badge>}</Td>
                        <Td className="max-w-[12rem] text-xs text-ink-700">{o.codes.length ? o.codes.join(', ') : '—'}</Td>
                      </tr>
                    )
                  })}
                </Table>
              </div>
            )}
          </div>

          {total > 0 && (
            <nav aria-label="Phân trang" className="flex flex-wrap items-center justify-between gap-2 border-t border-ink-100 px-4 py-3 text-sm">
              <span className="num text-ink-500">Hiển thị {fmtNum(offset + 1)}–{fmtNum(Math.min(offset + PAGE_SIZE, total))} / {fmtNum(total)} đơn</span>
              <div className="flex items-center gap-2">
                <Button size="sm" variant="secondary" disabled={offset === 0 || list.isFetching} onClick={() => go(Math.max(0, offset - PAGE_SIZE))}><ChevronLeft className="h-4 w-4" />Trước</Button>
                <span className="num text-ink-700">Trang {offset / PAGE_SIZE + 1}/{Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
                <Button size="sm" variant="secondary" disabled={offset + PAGE_SIZE >= total || list.isFetching} onClick={() => go(offset + PAGE_SIZE)}>Sau<ChevronRight className="h-4 w-4" /></Button>
              </div>
            </nav>
          )}
        </Card>

        <Notice tone="info">Đơn TikTok/Shopee là dữ liệu đồng bộ từ file đã nhập (chưa có kết nối API sàn). Xuất CSV chỉ gồm các dòng của trang đang xem.</Notice>
      </div>

      {detail && <OrderDetailModal order={detail} onClose={() => setDetail(null)} />}
    </>
  )
}
