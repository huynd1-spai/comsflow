import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Download, Plus, Search } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import {
  CarrierSelect, OfficeOnly, OrderCell, ReadOnlyNotice, ShipmentDrawer, ShipmentFormModal, ShipmentStateBadge, WarehouseSelect, useWmsAccess,
} from '../../components/wms-ui'
import { STATUS_FILTERS, STATUS_NAME, STATUS_ORDER, downloadText, exportShipmentsCsv, fmtDateTime, localToday, type ShipmentsPage } from '../../components/wms-model'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

const PAGE = 50

export default function WmsShipments() {
  return <OfficeOnly><ShipmentsList /></OfficeOnly>
}

function ShipmentsList() {
  const { from, to } = usePeriod()
  const { canManage: canWrite } = useWmsAccess()
  const [params, setParams] = useSearchParams()
  const [statuses, setStatuses] = useState<string[]>([])
  const [carrier, setCarrier] = useState('')
  const [warehouse, setWarehouse] = useState('')
  const [unlinked, setUnlinked] = useState(false)
  const [allTime, setAllTime] = useState(!!params.get('q'))
  const [search, setSearch] = useState(params.get('q') ?? '')
  const [q, setQ] = useState(params.get('q') ?? '')
  const [pageState, setPageState] = useState({ key: '', offset: 0 })
  const [open, setOpen] = useState<string | null>(null)
  const [creating, setCreating] = useState(params.get('new') === '1')
  const [exporting, setExporting] = useState(false)
  const [exportMsg, setExportMsg] = useState('')

  useEffect(() => {
    const t = window.setTimeout(() => setQ(search.trim()), 300)
    return () => window.clearTimeout(t)
  }, [search])

  const statusParam = statuses.join(',')
  const query = {
    status: statusParam || undefined, carrier_id: carrier || undefined, warehouse_id: warehouse || undefined, q: q || undefined,
    unlinked: unlinked || undefined, date_from: allTime ? undefined : from, date_to: allTime ? undefined : to,
  }
  const filterKey = JSON.stringify(query)
  const offset = pageState.key === filterKey ? pageState.offset : 0
  const list = useQuery({
    queryKey: ['wms', 'shipments', filterKey, offset],
    queryFn: () => get<ShipmentsPage>('/wms/shipments', { ...query, limit: PAGE, offset }),
    placeholderData: keepPreviousData,
  })
  const data = list.data
  const total = data?.total ?? 0
  const filtered = !!(statusParam || carrier || warehouse || q || unlinked)
  const go = (o: number) => setPageState({ key: filterKey, offset: o })
  const toggle = (s: string) => setStatuses((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]))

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
      <div className="space-y-4">
        <section aria-label="Tổng hợp theo trạng thái" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {STATUS_ORDER.map((s) => <Stat key={s} label={STATUS_NAME[s]} value={fmtNum(data?.by_status[s] ?? 0)} sub="Theo bộ lọc hiện tại" />)}
        </section>

        <Card>
          <div className="space-y-3">
            <div>
              <div id="wms-status-filter" className="mb-1 text-xs font-medium text-ink-500">Trạng thái (chọn nhiều)</div>
              <div role="group" aria-labelledby="wms-status-filter" className="flex flex-wrap gap-2">
                <button type="button" aria-pressed={statuses.length === 0} onClick={() => setStatuses([])}
                  className={`rounded-full border px-3 py-1 text-sm ${statuses.length === 0 ? 'border-brand-500 bg-brand-50 font-medium text-brand-700' : 'border-ink-100 bg-white text-ink-700 hover:bg-ink-50'}`}>Tất cả</button>
                {STATUS_FILTERS.map((f) => (
                  <button key={f.id} type="button" aria-pressed={statuses.includes(f.id)} onClick={() => toggle(f.id)}
                    className={`rounded-full border px-3 py-1 text-sm ${statuses.includes(f.id) ? 'border-brand-500 bg-brand-50 font-medium text-brand-700' : 'border-ink-100 bg-white text-ink-700 hover:bg-ink-50'}`}>{f.name}</button>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <label className="field block min-w-[12rem] flex-1">
                <span>Tìm theo mã vận đơn, mã đơn hàng, ĐVVC</span>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden />
                  <input type="search" className="!pl-8" value={search} onChange={(e) => { setSearch(e.target.value); if (params.get('q')) setParams({}, { replace: true }) }} />
                </div>
              </label>
              <CarrierSelect className="w-full sm:w-48" value={carrier} onChange={setCarrier} />
              <div className="w-full sm:w-44"><WarehouseSelect value={warehouse} onChange={setWarehouse} /></div>
              <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={unlinked} onChange={(e) => setUnlinked(e.target.checked)} />Chỉ vận đơn chưa gắn đơn</label>
              <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={allTime} onChange={(e) => setAllTime(e.target.checked)} />Mọi thời gian</label>
            </div>
            {!allTime && <p className="text-xs text-ink-500">Đang lọc theo kỳ {fmtDate(from)} – {fmtDate(to)} (ngày quét, hoặc ngày tạo với vận đơn chưa quét).</p>}
          </div>
        </Card>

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
                        <button type="button" className="text-left text-brand-700 hover:underline" onClick={(e) => { e.stopPropagation(); setOpen(s.id) }} aria-label={`Xem vận đơn ${s.tracking_code}`}>{s.tracking_code}</button>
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
          {total > 0 && (
            <nav aria-label="Phân trang" className="flex flex-wrap items-center justify-between gap-2 border-t border-ink-100 px-4 py-3 text-sm">
              <span className="num text-ink-500">Hiển thị {fmtNum(offset + 1)}–{fmtNum(Math.min(offset + PAGE, total))} / {fmtNum(total)} vận đơn</span>
              <div className="flex items-center gap-2">
                <Button size="sm" variant="secondary" disabled={offset === 0 || list.isFetching} onClick={() => go(Math.max(0, offset - PAGE))}><ChevronLeft className="h-4 w-4" />Trước</Button>
                <span className="num text-ink-700">Trang {offset / PAGE + 1}/{Math.max(1, Math.ceil(total / PAGE))}</span>
                <Button size="sm" variant="secondary" disabled={offset + PAGE >= total || list.isFetching} onClick={() => go(offset + PAGE)}>Sau<ChevronRight className="h-4 w-4" /></Button>
              </div>
            </nav>
          )}
        </Card>
        {exportMsg && <Notice tone="success">{exportMsg}</Notice>}
        <div className="flex flex-wrap gap-2 text-xs text-ink-500"><Badge tone="amber">Chưa gắn đơn</Badge><span>= vận đơn chưa có mã đơn hàng; xem trang Đối soát xuất kho để tìm đơn tương ứng.</span></div>
      </div>

      {open && <ShipmentDrawer id={open} onClose={() => setOpen(null)} />}
      {canWrite && <ShipmentFormModal open={creating} onClose={() => { setCreating(false); if (params.get('new')) setParams({}, { replace: true }) }} initialOrder={params.get('order') ?? ''} />}
    </>
  )
}
