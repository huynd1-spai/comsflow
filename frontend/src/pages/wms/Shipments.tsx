import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Download, Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Spinner, Stat, Table, Td, toastResult, Pagination, FilterBar, SearchInput, CopyButton } from '../../components/ui'
import {
  CarrierSelect, OfficeOnly, OrderCell, ReadOnlyNotice, ShipmentDrawer, ShipmentFormModal, ShipmentStateBadge, WarehouseSelect, useWmsAccess,
} from '../../components/wms-ui'
import { STATUS_FILTERS, STATUS_NAME, STATUS_ORDER, downloadText, exportShipmentsCsv, fmtDateTime, localToday, type ShipmentsPage } from '../../components/wms-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'
import { useListState, useUrlPage } from '../../lib/listState'
import { usePageSize } from '../../lib/prefs'


export default function WmsShipments() {
  return <OfficeOnly><ShipmentsList /></OfficeOnly>
}

function ShipmentsList() {
  const { from, to } = usePeriod()
  const { canManage: canWrite } = useWmsAccess()
  const [params, setParams] = useSearchParams()
  // `?q=` links (from other screens) search all time, as before.
  const [kept, keep] = useListState({ status: '', carrier: '', warehouse: '', unlinked: '', all: params.get('q') && !params.get('all') ? '1' : '', q: '' })
  const statuses = kept.status ? kept.status.split(',') : []
  const { carrier, warehouse, q } = kept
  const unlinked = kept.unlinked === '1'
  const allTime = kept.all === '1'
  const [search, setSearch] = useState(q)
  const [pageSize, setPageSize] = usePageSize()
  const [open, setOpen] = useState<string | null>(null)
  const [creating, setCreating] = useState(params.get('new') === '1')
  const [exporting, setExporting] = useState(false)
  const setExportMsg = toastResult

  useEffect(() => {
    if (search.trim() === q) return
    const t = window.setTimeout(() => keep({ q: search.trim() }), 300)
    return () => window.clearTimeout(t)
  }, [search, q, keep])
  useEffect(() => { setSearch(q) }, [q])

  const statusParam = statuses.join(',')
  const query = {
    status: statusParam || undefined, carrier_id: carrier || undefined, warehouse_id: warehouse || undefined, q: q || undefined,
    unlinked: unlinked || undefined, date_from: allTime ? undefined : from, date_to: allTime ? undefined : to,
  }
  const filterKey = JSON.stringify(query)
  const [page, go] = useUrlPage(`${filterKey}|${pageSize}`)
  const offset = (page - 1) * pageSize
  const list = useQuery({
    queryKey: ['wms', 'shipments', filterKey, offset, pageSize],
    queryFn: () => get<ShipmentsPage>('/wms/shipments', { ...query, limit: pageSize, offset }),
    placeholderData: keepPreviousData,
  })
  const data = list.data
  const total = data?.total ?? 0
  const filtered = !!(statusParam || carrier || warehouse || q || unlinked)
  const toggle = (s: string) => keep({ status: (statuses.includes(s) ? statuses.filter((x) => x !== s) : [...statuses, s]).join(',') })
  const reset = () => { setSearch(''); keep({ status: '', carrier: '', warehouse: '', unlinked: '', q: '' }) }

  async function doExport() {
    setExporting(true)
    setExportMsg('')
    try {
      const { csv, count, truncated } = await exportShipmentsCsv(query)
      downloadText(`van-don_${localToday()}.csv`, csv)
      setExportMsg(`Đã xuất ${fmtNum(count)} vận đơn${truncated ? ' (giới hạn 20.000 dòng, hãy thu hẹp bộ lọc)' : ''}.`)
    } catch (e) { setExportMsg((e as Error).message) } finally { setExporting(false) }
  }

  return (
    <>
      <PageHeader
        title="Danh sách vận đơn"
        subtitle="Mọi vận đơn: nhập từ tem PDF, file đơn hàng, danh sách rút gọn hoặc tạo tay. Bấm vào một dòng để xem sản phẩm, lịch sử quét và điều chỉnh."
        actions={(
          <>
            <Button variant="secondary" loading={exporting} disabled={!total} onClick={doExport}><Download className="h-4 w-4" />Xuất CSV (theo bộ lọc)</Button>
            {canWrite && <Button onClick={() => setCreating(true)}><Plus className="h-4 w-4" />Thêm vận đơn</Button>}
          </>
        )}
      />
      {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
      <div className="space-y-6">
        <section aria-label="Tổng hợp theo trạng thái" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {STATUS_ORDER.map((s) => <Stat key={s} label={STATUS_NAME[s]} value={fmtNum(data?.by_status[s] ?? 0)} sub="Theo bộ lọc hiện tại" />)}
        </section>

        <FilterBar label="Bộ lọc vận đơn">
          <SearchInput value={search} onChange={setSearch} label="Tìm theo mã vận đơn, mã đơn hàng hoặc ĐVVC" placeholder="Mã vận đơn, mã đơn, ĐVVC…" className="w-full md:w-80" />
          <CarrierSelect className="w-full sm:w-48" value={carrier} onChange={(v) => keep({ carrier: v })} />
          <div className="w-full sm:w-44"><WarehouseSelect value={warehouse} onChange={(v) => keep({ warehouse: v })} /></div>
          <label className="flex min-h-10 items-center gap-2 text-sm"><input type="checkbox" checked={unlinked} onChange={(e) => keep({ unlinked: e.target.checked ? '1' : '' })} />Chỉ vận đơn chưa gắn đơn</label>
          <label className="flex min-h-10 items-center gap-2 text-sm"><input type="checkbox" checked={allTime} onChange={(e) => keep({ all: e.target.checked ? '1' : '' })} />Mọi thời gian</label>
          <div role="group" aria-label="Trạng thái (chọn được nhiều)" className="flex w-full flex-wrap gap-2">
            <Button type="button" size="sm" aria-pressed={statuses.length === 0} onClick={() => keep({ status: '' })}>Mọi trạng thái</Button>
            {STATUS_FILTERS.map((x) => <Button key={x.id} type="button" size="sm" aria-pressed={statuses.includes(x.id)} onClick={() => toggle(x.id)}>{x.name}</Button>)}
            {filtered && <Button type="button" size="sm" variant="ghost" onClick={reset}>Xóa bộ lọc</Button>}
          </div>
          {!allTime && <p className="w-full text-[13px] text-ink-500">Đang lọc theo kỳ {fmtDate(from)} – {fmtDate(to)} (ngày quét, hoặc ngày tạo với vận đơn chưa quét).</p>}
        </FilterBar>

        <Card padded={false}>
          <div className="p-4">
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {data && data.items.length === 0 && <Empty>{filtered ? 'Không có vận đơn nào khớp bộ lọc.' : 'Chưa có vận đơn trong kỳ này. Nhập file nguồn ở trang "Nhập dữ liệu" hoặc thêm tay.'}</Empty>}
            {data && data.items.length > 0 && (
              <div className={list.isPlaceholderData ? 'opacity-60 transition' : 'transition'} aria-busy={list.isPlaceholderData}>
                <Table head={[{ label: 'Mã vận đơn' }, { label: 'ĐVVC' }, { label: 'Đơn hàng' }, { label: 'Kho' }, { label: 'Trạng thái' }, { label: 'Quét lúc' }, { label: 'Người quét' }, { label: 'Phiếu BG' }]}>
                  {data.items.map((s) => (
                    <tr key={s.id} className="cursor-pointer hover:bg-ink-50" onClick={() => setOpen(s.id)}>
                      <Td className="whitespace-nowrap font-mono font-medium">
                        <button type="button" className="text-left text-brand-700 hover:underline" onClick={(e) => { e.stopPropagation(); setOpen(s.id) }} aria-label={`Xem vận đơn ${s.tracking_code}`}>{s.tracking_code}</button><CopyButton value={s.tracking_code} label="mã vận đơn" />
                      </Td>
                      <Td>{s.carrier_name || '—'}</Td>
                      <Td><OrderCell s={s} /></Td>
                      <Td>{s.warehouse_name || '—'}</Td>
                      <Td><ShipmentStateBadge state={s.state} /></Td>
                      <Td className="num whitespace-nowrap">{fmtDateTime(s.scanned_at)}</Td>
                      <Td>{s.scanned_by_name || '—'}</Td>
                      <Td className="whitespace-nowrap">{s.handover_number || '—'}</Td>
                    </tr>
                  ))}
                </Table>
              </div>
            )}
          </div>
          {total > 0 && <Pagination page={page} pageSize={pageSize} total={total} unit="vận đơn" busy={list.isFetching} onPage={go} onPageSize={setPageSize} />}
        </Card>
        <div className="flex flex-wrap gap-2 text-xs text-ink-500"><Badge tone="amber">Chưa gắn đơn</Badge><span>= vận đơn chưa có mã đơn hàng; xem trang Đối soát xuất kho để tìm đơn tương ứng.</span></div>
      </div>

      {open && <ShipmentDrawer id={open} onClose={() => setOpen(null)} />}
      {canWrite && <ShipmentFormModal open={creating} onClose={() => { setCreating(false); if (params.get('new')) setParams({}, { replace: true }) }} initialOrder={params.get('order') ?? ''} />}
    </>
  )
}
