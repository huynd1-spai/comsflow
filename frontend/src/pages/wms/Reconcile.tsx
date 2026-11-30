import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Truck } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, PeriodPicker, Spinner, Stat, Table, Td, toastResult, Pagination, Copyable } from '../../components/ui'
import {
  CarrierSelect, HandoverStatusBadge, MutationError, OfficeOnly, OrderCell, ResultBadge, ShipmentDrawer, ShipmentStateBadge, WarehouseSelect, useWmsAccess,
} from '../../components/wms-ui'
import { SourceFiles } from '../../components/wms-sources'
import {
  CHANNEL_LABEL, ORDER_CHANNELS, RESULT_NAME, addDays, downloadText, exportShipmentsCsv, fmtAge, fmtDateTime, localToday, toCsv,
  type DashboardData, type Handover, type ReconcileData, type ScanExceptionItem, type ScanLogEntry, type ScanResult, type Shipment, type ShipmentsPage,
} from '../../components/wms-model'
import { usePeriod } from '../../context/PeriodContext'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct } from '../../lib/format'
import { usePageSize } from '../../lib/prefs'
import { useKept } from '../../lib/kept'

const TABS = [['parcels', 'Theo vận đơn'], ['sources', 'Theo file nguồn'], ['exceptions', 'Ngoại lệ'], ['scans', 'Nhật ký quét'], ['orders', 'Theo đơn hàng']] as const
type Tab = (typeof TABS)[number][0]

export default function WmsReconcile() {
  const [params, setParams] = useSearchParams()
  const tab: Tab = TABS.find(([id]) => id === params.get('tab'))?.[0] ?? 'parcels'
  return (
    <>
      <PageHeader title="Đối soát xuất kho" subtitle="Đối chiếu danh sách vận đơn cần xuất với lượt quét và bàn giao. Đối soát theo đơn hàng ở thẻ cuối." />
      <OfficeOnly>
        <div role="tablist" className="mb-4 flex flex-wrap gap-1 border-b border-ink-100">
          {TABS.map(([id, name]) => (
            <button key={id} role="tab" type="button" aria-selected={tab === id} onClick={() => setParams({ tab: id })}
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === id ? 'border-brand-500 font-semibold text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{name}</button>
          ))}
        </div>
        {tab === 'parcels' && <ByParcel />}
        {tab === 'sources' && <SourceFiles selected={params.get('source') ?? ''} onSelect={(id) => setParams(id ? { tab: 'sources', source: id } : { tab: 'sources' })} />}
        {tab === 'exceptions' && <Exceptions />}
        {tab === 'scans' && <ScanHistory />}
        {tab === 'orders' && <ByOrder />}
      </OfficeOnly>
    </>
  )
}

// ---------------------------------------------------------------- primary view: parcels by the date they must ship

const PARCEL_FILTERS = [
  ['eligible', 'Cần xuất', 'eligible'], ['unscanned', 'Chưa tít', 'unscanned'], ['waiting', 'Đã tít, chờ bàn giao', 'waiting'],
  ['handed_over', 'Đã bàn giao', 'handed'], ['exceptions', 'Ngoại lệ', 'exceptions'],
] as const

function ByParcel() {
  const navigate = useNavigate()
  const { canManage } = useWmsAccess()
  const [from, setFrom] = useKept('ByParcel.from', localToday())
  const [to, setTo] = useKept('ByParcel.to', localToday())
  const [warehouse, setWarehouse] = useKept('ByParcel.warehouse', '')
  const [carrier, setCarrier] = useKept('ByParcel.carrier', '')
  const [channel, setChannel] = useKept('ByParcel.channel', '')
  const [status, setStatus] = useKept<string>('ByParcel.status', 'unscanned')
  const [pageSize, setPageSize] = usePageSize()
  const [page, setPage] = useKept('due.page', 1)
  const offset = (page - 1) * pageSize
  const [picked, setPicked] = useState<Record<string, Shipment>>({})
  const [open, setOpen] = useState<string | null>(null)
  const setMsg = toastResult

  const filters = { warehouse_id: warehouse || undefined, carrier_id: carrier || undefined, channel: channel || undefined }
  const board = useQuery({ queryKey: ['wms', 'dashboard', from, to, filters], queryFn: () => get<DashboardData>('/wms/dashboard', { date_from: from, date_to: to, ...filters }), refetchInterval: 15_000 })
  const query = { ...filters, status, date_from: from, date_to: to, date_basis: 'due' }
  const list = useQuery({ queryKey: ['wms', 'shipments', 'due', query, offset, pageSize], queryFn: () => get<ShipmentsPage>('/wms/shipments', { ...query, limit: pageSize, offset }), refetchInterval: 15_000 })
  const reset = () => { setPage(1); setPicked({}) }
  const range = (a: string, b: string) => { setFrom(a); setTo(b); reset() }
  const chosen = Object.values(picked)
  const carriersChosen = new Set(chosen.map((s) => `${s.carrier_id ?? s.carrier_name}`))
  const warehousesChosen = new Set(chosen.map((s) => s.warehouse_id))
  const create = useMutation({ meta: { success: 'Đã tạo phiếu bàn giao.' },
    mutationFn: () => post<Handover>('/wms/handovers', {
      carrier_id: chosen[0].carrier_id, carrier_name: chosen[0].carrier_name, warehouse_id: chosen[0].warehouse_id, shipment_ids: chosen.map((s) => s.id),
    }),
    onSuccess: (h) => navigate(`/wms/handovers?id=${h.id}`),
  })
  const t = board.data?.totals
  const rows = list.data?.items ?? []
  const selectable = canManage && status === 'waiting'

  async function exportList() {
    try {
      const { csv, count, truncated } = await exportShipmentsCsv(query)
      downloadText(`doi-soat-van-don_${from}_${to}.csv`, csv)
      setMsg(`Đã xuất ${fmtNum(count)} vận đơn${truncated ? ' (giới hạn 20.000 dòng)' : ''}.`)
    } catch (e) { setMsg((e as Error).message) }
  }

  return (
    <div className="space-y-6">
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Ngày cần xuất từ"><input type="date" value={from} max={to} onChange={(e) => e.target.value && range(e.target.value, to)} /></Field>
          <Field label="đến"><input type="date" value={to} min={from} onChange={(e) => e.target.value && range(from, e.target.value)} /></Field>
          <div className="flex gap-1 pb-1">
            <Button size="sm" variant="ghost" onClick={() => range(localToday(), localToday())}>Hôm nay</Button>
            <Button size="sm" variant="ghost" onClick={() => range(addDays(localToday(), 1), addDays(localToday(), 1))}>Ngày mai</Button>
            <Button size="sm" variant="ghost" onClick={() => range(addDays(localToday(), -6), localToday())}>7 ngày</Button>
          </div>
          <div className="w-full sm:w-44"><WarehouseSelect value={warehouse} onChange={(v) => { setWarehouse(v); reset() }} /></div>
          <CarrierSelect className="w-full sm:w-44" value={carrier} onChange={(v) => { setCarrier(v); reset() }} />
          <Field label="Sàn / kênh" className="w-full sm:w-40"><select value={channel} onChange={(e) => { setChannel(e.target.value); reset() }}><option value="">Tất cả</option>{ORDER_CHANNELS.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
        </div>
        <p className="mt-2 text-xs text-ink-500">Vận đơn không có ngày cần xuất được tính vào ngày tạo.</p>
      </Card>
      <ErrorBox error={board.error} onRetry={() => board.refetch()} />
      <section aria-label="Tổng hợp" className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {PARCEL_FILTERS.map(([id, name, key]) => (
          <button key={id} type="button" aria-pressed={status === id} onClick={() => { setStatus(id); reset() }}
            className={`rounded-xl border-2 text-left ${status === id ? 'border-brand-500' : 'border-transparent'}`}>
            <Stat label={name} value={t ? fmtNum(t[key]) : '—'} sub={t && key === 'eligible' ? `Đã tít ${t.scan_rate == null ? '—' : fmtPct(t.scan_rate)} · bàn giao ${t.handover_rate == null ? '—' : fmtPct(t.handover_rate)}` : 'Bấm để xem danh sách'}
              tone={(key === 'unscanned' || key === 'exceptions') && t && t[key] ? 'bad' : 'neutral'} />
          </button>
        ))}
      </section>
      <Card padded={false} title={`${PARCEL_FILTERS.find(([id]) => id === status)?.[1]} (${fmtNum(list.data?.total ?? 0)})`}
        actions={(
          <>
            {selectable && <Button size="sm" disabled={!chosen.length || carriersChosen.size > 1 || warehousesChosen.size > 1} loading={create.isPending} onClick={() => create.mutate()}><Truck className="h-4 w-4" />Tạo phiếu bàn giao ({chosen.length})</Button>}
            <Button size="sm" variant="secondary" disabled={!list.data?.total} onClick={() => void exportList()}><Download className="h-4 w-4" />CSV</Button>
          </>
        )}>
        <div className="space-y-3 p-4">
          {selectable && (carriersChosen.size > 1 || warehousesChosen.size > 1) && <Notice tone="warning">Mỗi phiếu chỉ gồm kiện cùng một hãng và một kho.</Notice>}
          <MutationError error={create.error} />
          {list.isLoading && <Spinner />}
          <ErrorBox error={list.error} onRetry={() => list.refetch()} />
          {list.data && rows.length === 0 && <Empty>Không có vận đơn nào ở nhóm này.</Empty>}
          {rows.length > 0 && (
            <Table head={[...(selectable ? [{ label: 'Chọn' }] : []), { label: 'Mã vận đơn' }, { label: 'Đơn hàng' }, { label: 'Sàn / gian hàng' }, { label: 'ĐVVC' }, { label: 'Kho' }, { label: 'Ngày cần xuất' }, { label: 'Trạng thái' }, { label: 'Quét lúc' }, { label: 'Người quét' }]}>
              {rows.map((s) => (
                <tr key={s.id}>
                  {selectable && <Td><input type="checkbox" aria-label={`Chọn ${s.tracking_code}`} disabled={!!s.handover_id} checked={!!picked[s.id]}
                    onChange={(e) => setPicked((cur) => { const next = { ...cur }; if (e.target.checked) next[s.id] = s; else delete next[s.id]; return next })} /></Td>}
                  <Td className="whitespace-nowrap font-mono"><Copyable value={s.tracking_code} label="mã vận đơn"><button type="button" className="text-brand-700 hover:underline" onClick={() => setOpen(s.id)}>{s.tracking_code}</button></Copyable></Td>
                  <Td><OrderCell s={s} /></Td>
                  <Td>{[CHANNEL_LABEL[s.order_channel] ?? s.order_channel, s.shop].filter(Boolean).join(' · ') || '—'}</Td>
                  <Td>{s.carrier_name || '—'}</Td>
                  <Td>{s.warehouse_name || '—'}</Td>
                  <Td className="whitespace-nowrap">{s.ship_date ? fmtDate(s.ship_date) : '—'}</Td>
                  <Td><ShipmentStateBadge state={s.state} />{s.handover_number && <span className="ml-1 text-xs text-ink-500">{s.handover_number}</span>}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(s.scanned_at)}</Td>
                  <Td>{s.scanned_by_name || '—'}</Td>
                </tr>
              ))}
            </Table>
          )}
          {(list.data?.total ?? 0) > 0 && <Pagination page={page} pageSize={pageSize} total={list.data!.total} unit="vận đơn" busy={list.isFetching} onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1) }} />}
        </div>
      </Card>
      {open && <ShipmentDrawer id={open} onClose={() => setOpen(null)} />}
    </div>
  )
}

// ---------------------------------------------------------------- exceptions queue and scan history

function Exceptions() {
  const qc = useQueryClient()
  const { canManage } = useWmsAccess()
  const [status, setStatus] = useKept<'open' | 'resolved'>('Exceptions.status', 'open')
  const [target, setTarget] = useState<ScanExceptionItem | null>(null)
  const [reason, setReason] = useState('')
  const q = useQuery({ queryKey: ['wms', 'exceptions', status], queryFn: () => get<{ total: number; items: ScanExceptionItem[] }>('/wms/exceptions', { status }) })
  const resolve = useMutation({ meta: { success: 'Đã xử lý ngoại lệ.' },
    mutationFn: () => post(`/wms/exceptions/${target!.id}/resolve`, { reason }),
    onSuccess: () => { setTarget(null); setReason(''); void qc.invalidateQueries({ queryKey: ['wms', 'exceptions'] }) },
  })
  return (
    <Card padded={false} title={`Hàng đợi ngoại lệ (${fmtNum(q.data?.total ?? 0)})`}
      actions={<select className="!w-auto" aria-label="Trạng thái ngoại lệ" value={status} onChange={(e) => setStatus(e.target.value as 'open' | 'resolved')}><option value="open">Đang mở</option><option value="resolved">Đã đóng</option></select>}>
      <div className="p-4">
        <p className="mb-3 text-sm text-ink-500">Đóng một ngoại lệ chỉ ghi lại kết quả kiểm tra; không tự đánh dấu đã xuất kho. Mã “chờ đối soát” tự đóng khi file nguồn khớp.</p>
        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.data && q.data.items.length === 0 && <Empty>Không có ngoại lệ nào.</Empty>}
        {q.data && q.data.items.length > 0 && (
          <Table head={[{ label: 'Lúc' }, { label: 'Mã' }, { label: 'Loại' }, { label: 'Người quét' }, { label: 'Kho' }, { label: status === 'open' ? 'Mô tả' : 'Kết quả kiểm tra' }, { label: '' }]}>
            {q.data.items.map((x) => (
              <tr key={x.id}>
                <Td className="num whitespace-nowrap">{fmtDateTime(x.at)}</Td>
                <Td className="break-all font-mono"><Copyable value={x.code} label="mã">{x.code}</Copyable></Td>
                <Td><ResultBadge result={x.kind} /></Td>
                <Td>{x.by || '—'}</Td>
                <Td>{x.warehouse_name || '—'}</Td>
                <Td className="text-xs">{status === 'open' ? x.message : `${x.reason} (${x.resolved_by}, ${fmtDateTime(x.resolved_at)})`}</Td>
                <Td>{status === 'open' && canManage && <Button size="sm" variant="secondary" onClick={() => { resolve.reset(); setTarget(x) }}>Đóng…</Button>}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      <Modal open={!!target} title={`Đóng ngoại lệ ${target?.code ?? ''}`} onClose={() => setTarget(null)}
        footer={<><Button variant="secondary" onClick={() => setTarget(null)}>Quay lại</Button><Button loading={resolve.isPending} disabled={reason.trim().length < 8} onClick={() => resolve.mutate()}>Ghi kết quả và đóng</Button></>}>
        <div className="space-y-3">
          <Field label="Kết quả kiểm tra (ít nhất 8 ký tự) *"><textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <MutationError error={resolve.error} />
        </div>
      </Modal>
    </Card>
  )
}

const HISTORY_RESULTS: ScanResult[] = ['ok', 'duplicate', 'pending', 'cancelled', 'blocked', 'warehouse_mismatch', 'carrier_mismatch', 'invalid']

function ScanHistory() {
  const [result, setResult] = useState('')
  const [code, setCode] = useKept('ScanHistory.code', '')
  const q = useQuery({ queryKey: ['wms', 'scans', result, code], queryFn: () => get<ScanLogEntry[]>('/wms/scans', { result, code, limit: 500 }) })
  return (
    <Card padded={false} title="Nhật ký quét (500 lượt gần nhất)"
      actions={(
        <>
          <input className="!w-44" placeholder="Tìm mã…" aria-label="Tìm mã" value={code} onChange={(e) => setCode(e.target.value)} />
          <select className="!w-auto" aria-label="Kết quả" value={result} onChange={(e) => setResult(e.target.value)}><option value="">Mọi kết quả</option>{HISTORY_RESULTS.map((r) => <option key={r} value={r}>{RESULT_NAME[r]}</option>)}</select>
        </>
      )}>
      <div className="p-4">
        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.data && q.data.length === 0 && <Empty>Không có lượt quét nào.</Empty>}
        {q.data && q.data.length > 0 && (
          <Table head={[{ label: 'Lúc' }, { label: 'Mã' }, { label: 'Kết quả' }, { label: 'Người quét' }, { label: 'Ca' }, { label: 'Kho' }, { label: 'ĐVVC' }, { label: 'Đơn' }, { label: 'Cách nhập' }]}>
            {q.data.map((r) => (
              <tr key={r.id}>
                <Td className="num whitespace-nowrap">{fmtDateTime(r.at)}</Td>
                <Td className="break-all font-mono"><Copyable value={r.code} label="mã">{r.code}</Copyable></Td>
                <Td><ResultBadge result={r.result} />{r.reconciled && <span className="ml-1 text-xs text-ink-500">quét trước, khớp sau</span>}</Td>
                <Td>{r.by || '—'}</Td>
                <Td>{r.shift || '—'}</Td>
                <Td>{r.warehouse_name || '—'}</Td>
                <Td>{r.carrier_name || '—'}</Td>
                <Td>{r.order_number || '—'}</Td>
                <Td className="uppercase">{r.method}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- order reconciliation (orders that must ship vs parcels)

function Section({ title, count, shown, children, note }: { title: string; count: number; shown: number; children: ReactNode; note?: string }) {
  return (
    <Card title={<span>{title} <Badge tone={count ? 'amber' : 'green'}>{fmtNum(count)}</Badge></span>} padded={false}>
      <div className="p-4">
        {count === 0 ? <Empty>Không có mục nào: đã khớp.</Empty> : children}
        {count > shown && <p className="mt-2 text-xs text-ink-500">Chỉ hiển thị {fmtNum(shown)} / {fmtNum(count)} mục (cũ nhất trước).</p>}
        {note && <p className="mt-2 text-xs text-ink-500">{note}</p>}
      </div>
    </Card>
  )
}

function ByOrder() {
  const { from, to } = usePeriod()
  const [stale, setStale] = useKept('ByOrder.stale', 24)
  const q = useQuery({
    queryKey: ['wms', 'reconcile', from, to, stale],
    queryFn: () => get<ReconcileData>('/wms/reconcile', { date_from: from, date_to: to, stale_hours: stale }),
  })
  const d = q.data
  const s = d?.summary

  function exportUnshipped() {
    if (!d) return
    downloadText(`don-chua-xuat-kho_${from}_${to}.csv`, toCsv([
      ['Số đơn', 'Kênh', 'Ngày đơn', 'Khách hàng', 'SL', 'Tuổi đơn (giờ)', 'Đã có vận đơn chưa quét'],
      ...d.unshipped_orders.map((o) => [o.number, CHANNEL_LABEL[o.channel] ?? o.channel, o.date, o.customer, o.qty, o.age_hours, o.has_pending_shipment ? 'Có' : 'Không']),
    ]))
  }

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-1">
          <PeriodPicker />
          <p className="text-sm text-ink-500">Đơn cần giao trong kỳ {fmtDate(from)} – {fmtDate(to)} so với vận đơn đã quét xuất kho.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-sm">Tồn chưa bàn giao quá
            <input type="number" min={1} max={2160} className="!w-20" value={stale} onChange={(e) => setStale(Math.max(1, Math.min(2160, Number(e.target.value) || 24)))} aria-label="Ngưỡng giờ tồn chưa bàn giao" />giờ
          </label>
          <Button variant="secondary" onClick={exportUnshipped} disabled={!d || d.unshipped_orders.length === 0}><Download className="h-4 w-4" />Xuất đơn chưa xuất kho</Button>
        </div>
      </div>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && s && (
        <div className="space-y-4">
          <section aria-label="Tóm tắt đối soát" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Đơn cần xuất kho" value={fmtNum(s.orders_expected)} sub="Không gồm đơn Nháp / Đã hủy / Hoàn-trả" />
            <Stat label="Tỷ lệ đã quét xuất kho" value={fmtPct(s.ship_rate)} sub={`${fmtNum(s.orders_shipped)} / ${fmtNum(s.orders_expected)} đơn`} tone={s.orders_expected && s.ship_rate < 0.9 ? 'bad' : 'good'} />
            <Stat label="Đơn chưa có vận đơn quét" value={fmtNum(s.orders_unshipped)} sub={`${fmtNum(s.orders_unshipped_over_48h)} đơn quá 48 giờ`} tone={s.orders_unshipped_over_48h ? 'bad' : 'neutral'} />
            <Stat label="Tỷ lệ đã bàn giao" value={fmtPct(s.handover_rate)} sub={`${fmtNum(s.handed_over_in_period)} / ${fmtNum(s.scanned_in_period)} vận đơn đã quét trong kỳ`} />
            <Stat label="Vận đơn quét chưa có đơn" value={fmtNum(s.unmatched_scans)} sub={`${fmtPct(s.unmatched_rate)} số đã quét`} tone={s.unmatched_scans ? 'bad' : 'neutral'} />
            <Stat label={`Tồn chưa bàn giao > ${s.stale_hours} giờ`} value={fmtNum(s.stale_count)} sub="Tính đến hiện tại, không phụ thuộc kỳ" tone={s.stale_count ? 'bad' : 'neutral'} />
            <Stat label="Kiện chênh lệch bàn giao" value={fmtNum(s.discrepancy_parcels)} sub={`${fmtNum(s.handovers_with_discrepancy)} phiếu · ròng ${s.discrepancy_net > 0 ? '+' : ''}${fmtNum(s.discrepancy_net)}`} tone={s.discrepancy_parcels ? 'bad' : 'neutral'} />
            <Stat label="Tỷ lệ quét trùng" value={fmtPct(s.duplicate_rate)} sub={`${fmtNum(s.duplicate_scans)} / ${fmtNum(s.scan_attempts)} lượt quét`} />
            <Stat label="Mã chờ file đối soát" value={fmtNum(s.pending_codes)} sub={`${fmtNum(s.pending_stale_codes)} mã chờ quá ${s.stale_hours} giờ · chưa tính là đã xuất`} tone={s.pending_stale_codes ? 'bad' : 'neutral'} />
          </section>

          <Section title="Đơn chưa có vận đơn quét xuất kho" count={d.unshipped_total} shown={d.unshipped_orders.length}
            note="Khớp theo mã đơn / số đơn đã gắn trên vận đơn, hoặc cột 'Mã vận đơn' của file Shopee Order.all nếu có. Đơn có dấu 'đã có vận đơn nhưng chưa quét' là vận đơn đã tạo/nhập nhưng chưa ai quét.">
            <Table head={[{ label: 'Số đơn' }, { label: 'Kênh' }, { label: 'Ngày đơn' }, { label: 'Khách hàng' }, { label: 'SL', right: true }, { label: 'Tuổi đơn' }, { label: 'Vận đơn' }, { label: '' }]}>
              {d.unshipped_orders.map((o) => (
                <tr key={`${o.channel}:${o.ref}`} className={o.age_hours > 48 ? 'bg-rose-50/50' : ''}>
                  <Td className="whitespace-nowrap font-medium"><Copyable value={o.number} label="số đơn"><Link className="text-brand-700 hover:underline" to={`/orders/list?channel=${o.channel}`} title="Mở danh sách đơn của kênh này">{o.number}</Link></Copyable></Td>
                  <Td>{CHANNEL_LABEL[o.channel] ?? o.channel}</Td>
                  <Td className="whitespace-nowrap">{fmtDate(o.date)}</Td>
                  <Td className="max-w-[14rem] truncate">{o.customer || '—'}</Td>
                  <Td right>{fmtNum(o.qty)}</Td>
                  <Td className={`whitespace-nowrap ${o.age_hours > 48 ? 'font-medium text-rose-700' : ''}`}>{fmtAge(o.age_hours)}</Td>
                  <Td>{o.has_pending_shipment ? <Badge tone="amber">Đã có vận đơn, chưa quét</Badge> : <span className="text-ink-500">Chưa có</span>}</Td>
                  <Td className="whitespace-nowrap"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?new=1&order=${encodeURIComponent(o.number)}`}>Tạo vận đơn</Link></Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title="Vận đơn đã quét nhưng chưa có đơn hàng" count={d.unmatched_total} shown={d.unmatched_shipments.length}
            note="Vận đơn không có mã đơn và không thấy trong cột mã vận đơn của file Shopee đã nhập. Mở chi tiết để gắn mã đơn.">
            <Table head={[{ label: 'Mã vận đơn' }, { label: 'ĐVVC' }, { label: 'Quét lúc' }, { label: 'Người quét' }, { label: 'Kho' }, { label: 'Đơn hàng' }]}>
              {d.unmatched_shipments.map((x) => (
                <tr key={x.id}>
                  <Td className="whitespace-nowrap font-mono"><Copyable value={x.tracking_code} label="mã vận đơn"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(x.tracking_code)}`}>{x.tracking_code}</Link></Copyable></Td>
                  <Td>{x.carrier_name || '—'}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.scanned_at)}</Td>
                  <Td>{x.scanned_by_name || '—'}</Td>
                  <Td>{x.warehouse_name || '—'}</Td>
                  <Td><OrderCell s={x} /></Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title={`Đã quét nhưng chưa bàn giao quá ${s.stale_hours} giờ`} count={d.stale_total} shown={d.stale_shipments.length}>
            <Table head={[{ label: 'Mã vận đơn' }, { label: 'ĐVVC' }, { label: 'Đơn hàng' }, { label: 'Quét lúc' }, { label: 'Tồn' }, { label: 'Người quét' }]}>
              {d.stale_shipments.map((x) => (
                <tr key={x.id}>
                  <Td className="whitespace-nowrap font-mono"><Copyable value={x.tracking_code} label="mã vận đơn"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(x.tracking_code)}`}>{x.tracking_code}</Link></Copyable></Td>
                  <Td>{x.carrier_name || '—'}</Td>
                  <Td><OrderCell s={x} /></Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.scanned_at)}</Td>
                  <Td className={`whitespace-nowrap ${(x.age_hours ?? 0) > 72 ? 'font-medium text-rose-700' : ''}`}>{fmtAge(x.age_hours)}</Td>
                  <Td>{x.scanned_by_name || '—'}</Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title="Phiếu bàn giao có chênh lệch" count={d.discrepancy_handovers.length} shown={d.discrepancy_handovers.length}
            note="Chênh lệch = số kiện vận chuyển nhận − số kiện đã quét trong phiếu. Hệ thống chưa chỉ ra kiện cụ thể bị thiếu/dư.">
            <Table head={[{ label: 'Phiếu' }, { label: 'ĐVVC' }, { label: 'Xác nhận lúc' }, { label: 'Đã quét', right: true }, { label: 'VC nhận', right: true }, { label: 'Chênh lệch', right: true }, { label: 'Ghi chú' }, { label: 'Trạng thái' }]}>
              {d.discrepancy_handovers.map((h) => (
                <tr key={h.id}>
                  <Td className="whitespace-nowrap font-medium"><Copyable value={h.number} label="số phiếu"><Link className="text-brand-700 hover:underline" to={`/wms/handovers?id=${h.id}`}>{h.number}</Link></Copyable></Td>
                  <Td>{h.carrier_name}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(h.confirmed_at)}</Td>
                  <Td right>{fmtNum(h.expected_count)}</Td>
                  <Td right>{fmtNum(h.carrier_count)}</Td>
                  <Td right className={(h.discrepancy ?? 0) < 0 ? 'font-semibold text-rose-600' : 'font-semibold text-amber-700'}>{(h.discrepancy ?? 0) > 0 ? '+' : ''}{fmtNum(h.discrepancy)}</Td>
                  <Td className="max-w-[16rem] text-xs">{h.confirm_note || '—'}</Td>
                  <Td><HandoverStatusBadge status={h.status} /></Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Section title="Mã vận đơn bị quét trùng" count={d.duplicate_scans.length} shown={d.duplicate_scans.length}>
            <Table head={[{ label: 'Mã vận đơn' }, { label: 'Số lần trùng', right: true }, { label: 'Lần đầu' }, { label: 'Lần cuối' }]}>
              {d.duplicate_scans.map((x) => (
                <tr key={x.code}>
                  <Td className="font-mono"><Copyable value={x.code} label="mã vận đơn"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(x.code)}`}>{x.code}</Link></Copyable></Td>
                  <Td right>{fmtNum(x.count)}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.first_at)}</Td>
                  <Td className="num whitespace-nowrap">{fmtDateTime(x.last_at)}</Td>
                </tr>
              ))}
            </Table>
          </Section>

          <Notice tone="info">
            <ul className="list-disc pl-5">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </Notice>
          <p className="text-xs text-ink-500">Cập nhật lúc {fmtDateTime(d.generated_at)}. Đơn TikTok/Shopee lấy từ file đã nhập (chưa có kết nối API sàn).</p>
        </div>
      )}
    </>
  )
}
