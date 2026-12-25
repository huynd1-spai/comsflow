import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, CopyButton, Empty, ErrorBox, FilterBar, Notice, PageHeader, Pagination, SearchInput, Spinner, Stat, Table, Td } from '../../components/ui'
import { OrderDetailModal } from '../../components/orders-detail'
import {
  CHANNEL_NAME, ORDER_CHANNELS, STATUS_ORDER, STATUS_NAME, ordersListToCsv,
  type OrderChannel, type OrdersPage, type UnifiedOrder,
} from '../../components/orders-model'
import { OrderChannelBadge, OrderStatusBadge } from '../../components/orders-parts'
import { COUNTED_STATUSES, WORK_GROUPS } from '../../components/overview-model'
import { downloadText } from '../../components/retail-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { useListState } from '../../lib/listState'
import { usePageSize } from '../../lib/prefs'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

const STATUS_GROUPS = [...Object.values(WORK_GROUPS).filter((g) => g.statuses.includes(',')).map((g) => ({ value: g.statuses as string, label: g.label as string })), { value: COUNTED_STATUSES, label: 'Có tính doanh thu' }]

export default function OrdersList() {
  const { from, to } = usePeriod()
  const [f, setF] = useListState({ channel: '', status: '', q: '' })
  const [params, setParams] = useSearchParams()
  const [pageSize, setPageSize] = usePageSize()
  const [search, setSearch] = useState(f.q)
  const [detail, setDetail] = useState<UnifiedOrder | null>(null)
  const channels = f.channel.split(',').filter((c): c is OrderChannel => (ORDER_CHANNELS as string[]).includes(c))
  const { status, q } = f
  const channelParam = channels.join(',')
  const page = Math.max(1, Number(params.get('page')) || 1)
  const offset = (page - 1) * pageSize

  const go = (p: number) => {
    const next = new URLSearchParams(window.location.search)
    if (p <= 1) next.delete('page'); else next.set('page', String(p))
    setParams(next, { replace: true })
  }

  useEffect(() => {
    if (search.trim() === q) return
    const t = window.setTimeout(() => setF({ q: search.trim() }), 300)
    return () => window.clearTimeout(t)
  }, [search, q, setF])
  useEffect(() => { setSearch(q) }, [q])

  // Requests are keyed by every filter, so a slow older answer can never replace a newer one.
  const list = useQuery({
    queryKey: ['orders', 'list', from, to, channelParam, status, q, offset, pageSize],
    queryFn: () => get<OrdersPage>('/orders', { date_from: from, date_to: to, channel: channelParam || undefined, status: status || undefined, q: q || undefined, limit: pageSize, offset }),
    placeholderData: keepPreviousData,
  })
  const data = list.data
  const items = data?.items ?? []
  const total = data?.total ?? 0
  const filtered = !!(channelParam || status || q)

  const toggle = (c: OrderChannel) => setF({ channel: (channels.includes(c) ? channels.filter((x) => x !== c) : [...channels, c]).join(',') })
  const reset = () => { setSearch(''); setF({ channel: '', status: '', q: '' }) }

  // A new period or a smaller result must not leave the list on a page that no longer exists.
  const pages = Math.max(1, Math.ceil(total / pageSize))
  useEffect(() => { if (data && !list.isPlaceholderData && page > pages) go(pages) })

  return (
    <>
      <PageHeader
        title="Danh sách đơn"
        subtitle="Gộp đơn TikTok, Shopee, bán lẻ, sỉ và nội bộ. Bấm số đơn hoặc dòng để xem nhanh chi tiết."
        actions={(
          <Button variant="secondary" disabled={!items.length} onClick={() => downloadText(`don-hang_${from}_${to}_trang-${page}.csv`, ordersListToCsv(items))}>
            <Download className="h-4 w-4" />Xuất CSV trang này
          </Button>
        )}
      />

      <div className="space-y-6">
        <section aria-label="Tổng hợp theo bộ lọc" className="grid gap-4 sm:grid-cols-2">
          <Stat label="Số đơn khớp bộ lọc" value={fmtNum(total)} unit="đơn" sub={filtered ? 'Đang lọc' : 'Cả kỳ, mọi kênh'} />
          <Stat label="Doanh thu bộ lọc" value={fmtVnd(data?.total_revenue)} sub="Mọi trang của bộ lọc, không gồm Nháp, Đã hủy, Hoàn/trả" />
        </section>

        <FilterBar label="Bộ lọc danh sách đơn">
          <SearchInput value={search} onChange={setSearch} label="Tìm theo số đơn, khách hàng hoặc mã sản phẩm" placeholder="Số đơn, khách, mã SP… VD: MIU25" className="w-full md:w-80" />
          <select className="!w-auto max-md:!w-full" value={status} onChange={(e) => setF({ status: e.target.value })} aria-label="Trạng thái">
            <option value="">Mọi trạng thái</option>
            <optgroup label="Theo nhóm việc">{STATUS_GROUPS.map((g) => <option key={g.value} value={g.value}>{g.label}</option>)}</optgroup>
            <optgroup label="Một trạng thái">{STATUS_ORDER.map((x) => <option key={x} value={x}>{STATUS_NAME[x]}</option>)}</optgroup>
            {status && ![...STATUS_GROUPS.map((g) => g.value), ...STATUS_ORDER].includes(status) && <option value={status}>{status.split(',').map((x) => STATUS_NAME[x] ?? x).join(', ')}</option>}
          </select>
          <div role="group" aria-label="Kênh bán (chọn được nhiều)" className="flex flex-wrap gap-2">
            <Button type="button" size="sm" aria-pressed={channels.length === 0} onClick={() => setF({ channel: '' })}>Mọi kênh</Button>
            {ORDER_CHANNELS.map((c) => <Button key={c} type="button" size="sm" aria-pressed={channels.includes(c)} onClick={() => toggle(c)}>{CHANNEL_NAME[c]}</Button>)}
          </div>
          {filtered && <Button type="button" size="sm" variant="ghost" onClick={reset}>Xóa bộ lọc</Button>}
        </FilterBar>

        <Card title="Đơn hàng" description={`${fmtNum(total)} đơn trong kỳ ${fmtDate(from)} – ${fmtDate(to)}`} padded={false}>
          <div className={list.isLoading || list.error || (data && !items.length) ? 'p-5' : ''}>
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {data && items.length === 0 && (
              <Empty action={filtered ? <Button type="button" variant="secondary" onClick={reset}>Xóa bộ lọc</Button> : undefined}>{filtered ? 'Không có đơn nào khớp bộ lọc trong kỳ này.' : 'Chưa có đơn nào trong kỳ này. Hãy nhập file đơn TikTok/Shopee hoặc tạo đơn bán lẻ, sỉ, nội bộ.'}</Empty>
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
                          <span className="inline-flex items-center gap-1">
                            <button type="button" className="text-left font-semibold text-brand-700 underline-offset-2 hover:underline" aria-label={`Xem chi tiết đơn ${o.number}`} onClick={(e) => { e.stopPropagation(); setDetail(o) }}>{o.number}</button>
                            <CopyButton value={o.number} label="số đơn" />
                          </span>
                        </Td>
                        <Td><OrderChannelBadge channel={o.channel} /></Td>
                        <Td className="max-w-[14rem] truncate"><span title={o.customer || undefined}>{o.customer || '—'}</span></Td>
                        <Td right className={dim}>{fmtNum(o.qty)}</Td>
                        <Td right className={dim}>{fmtNum(o.revenue)}</Td>
                        <Td>
                          <div className="flex flex-wrap items-center gap-1">
                            <OrderStatusBadge status={o.status} label={o.status_label} />
                            {o.status_text && o.status_text !== o.status_label && <span className="text-xs text-ink-500">{o.status_text}</span>}
                          </div>
                        </Td>
                        <Td className="whitespace-nowrap"><Badge icon={false}>{o.source === 'imported' ? 'File nhập' : 'Trong ERP'}</Badge></Td>
                        <Td className="max-w-[12rem] text-xs text-ink-700">{o.codes.length ? o.codes.join(', ') : '—'}</Td>
                      </tr>
                    )
                  })}
                </Table>
              </div>
            )}
          </div>

          {total > 0 && <Pagination page={page} pageSize={pageSize} total={total} unit="đơn" busy={list.isFetching} onPage={go} onPageSize={(n) => { setPageSize(n); go(1) }} />}
        </Card>

        <Notice tone="info">Đơn TikTok/Shopee là dữ liệu đồng bộ từ file đã nhập (chưa có kết nối API sàn). Xuất CSV chỉ gồm các dòng của trang đang xem.</Notice>
      </div>

      {detail && <OrderDetailModal order={detail} onClose={() => setDetail(null)} />}
    </>
  )
}
