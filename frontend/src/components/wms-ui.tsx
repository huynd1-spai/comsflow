import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, ShieldAlert, Trash2, X } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, del, get, post, put } from '../lib/api'
import { useAuth } from '../context/AuthContext'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Spinner } from './ui'
import {
  CHANNEL_LABEL, HANDOVER_NAME, ORDER_CHANNELS, RESULT_NAME, SOURCE_NAME, STATE_NAME, STATE_TONE, fmtDateTime, orderLabel, resultTone,
  type Carrier, type HandoverStatus, type ScanResult, type Shipment, type ShipmentDetail, type ShipmentState, type Warehouse,
} from './wms-model'

/** The server enforces the same rules: a warehouse account scans; the office reads; owner / admin / manager change things. */
export function useWmsAccess() {
  const { workspace } = useAuth()
  const role = workspace?.role ?? ''
  const canScan = !!workspace?.can.modules.wms.write
  const canManage = ['owner', 'admin', 'manager'].includes(role)
  const isOffice = canManage || role === 'accountant'
  return { canScan, canManage, isOffice }
}

/** Pages with lists and reports are for the office; a warehouse account is pointed to its scan station. */
export function OfficeOnly({ children }: { children: ReactNode }) {
  const { isOffice } = useWmsAccess()
  if (isOffice) return <>{children}</>
  return (
    <Notice tone="info">
      Trang này dành cho quản lý và kế toán. Tài khoản kho dùng trang <Link className="font-medium underline" to="/wms">Quét vận đơn</Link>; cần xem hoặc sửa dữ liệu hãy nhờ quản lý.
    </Notice>
  )
}

export function useWarehouses() {
  return useQuery({ queryKey: ['wms', 'warehouses'], queryFn: () => get<Warehouse[]>('/wms/warehouses'), staleTime: 60_000 })
}
export function useCarriers() {
  return useQuery({ queryKey: ['wms', 'carriers'], queryFn: () => get<Carrier[]>('/wms/carriers'), staleTime: 60_000 })
}

export function ReadOnlyNotice() {
  return <Notice tone="info">Bạn chỉ có quyền xem. Nhập file, bàn giao và chỉnh sửa dành cho chủ shop, quản trị và quản lý.</Notice>
}

export const ShipmentStateBadge = ({ state }: { state: ShipmentState }) => <Badge tone={STATE_TONE[state]}>{STATE_NAME[state]}</Badge>
export const HandoverStatusBadge = ({ status }: { status: HandoverStatus }) =>
  <Badge tone={status === 'confirmed' ? 'green' : status === 'open' ? 'amber' : 'red'}>{HANDOVER_NAME[status]}</Badge>
export const ResultBadge = ({ result }: { result: ScanResult }) => <Badge tone={resultTone(result)}>{RESULT_NAME[result] ?? result}</Badge>

export function WarehouseSelect({ value, onChange, label = 'Kho', allowEmpty = true, emptyLabel = 'Tất cả kho' }:
  { value: string; onChange: (v: string) => void; label?: string; allowEmpty?: boolean; emptyLabel?: string }) {
  const q = useWarehouses()
  return (
    <Field label={label}>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {allowEmpty && <option value="">{emptyLabel}</option>}
        {(q.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
      </select>
    </Field>
  )
}

export function CarrierSelect({ value, onChange, label = 'Đơn vị vận chuyển', emptyLabel = 'Tất cả', className }:
  { value: string; onChange: (v: string) => void; label?: string; emptyLabel?: string; className?: string }) {
  const q = useCarriers()
  return (
    <Field label={label} className={className}>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{emptyLabel}</option>
        {(q.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select>
    </Field>
  )
}

export function OrderCell({ s }: { s: Pick<Shipment, 'order_number' | 'order_ref'> }) {
  const label = orderLabel(s)
  return label ? <span>{label}</span> : <Badge tone="amber">Chưa gắn đơn</Badge>
}

/** Shows server errors for a mutation, including the version-conflict message. */
export function MutationError({ error }: { error: unknown }) {
  if (!error) return null
  const conflict = error instanceof ApiError && error.status === 409
  return (
    <div className="space-y-2">
      <ErrorBox error={error} />
      {conflict && <Notice tone="warning">Dữ liệu vừa được người khác thay đổi; danh sách đã được tải lại, hãy kiểm tra rồi thử lại.</Notice>}
    </div>
  )
}

// ---------------------------------------------------------------- create shipment

export function ShipmentFormModal({ open, onClose, initialOrder = '', onSaved }:
  { open: boolean; onClose: () => void; initialOrder?: string; onSaved?: (s: Shipment) => void }) {
  const qc = useQueryClient()
  const carriers = useCarriers()
  const warehouses = useWarehouses()
  const [code, setCode] = useState('')
  const [carrierId, setCarrierId] = useState('')
  const [order, setOrder] = useState(initialOrder)
  const [channel, setChannel] = useState('')
  const [warehouseId, setWarehouseId] = useState('')
  const [note, setNote] = useState('')
  const save = useMutation({
    mutationFn: () => post<Shipment>('/wms/shipments', {
      tracking_code: code, carrier_id: carrierId || null, order_ref: order, order_channel: order ? channel : '',
      warehouse_id: warehouseId ? Number(warehouseId) : null, note,
    }),
    onSuccess: (s) => { void qc.invalidateQueries({ queryKey: ['wms'] }); onSaved?.(s); setCode(''); setNote(''); onClose() },
  })
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate() }
  return (
    <Modal open={open} title="Thêm vận đơn" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button type="submit" form="wms-shipment-form" loading={save.isPending} disabled={!code.trim()}>Lưu vận đơn</Button></>}>
      <form id="wms-shipment-form" onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="Mã vận đơn *" className="sm:col-span-2" hint="Bỏ khoảng trắng và viết hoa; 4–80 ký tự A–Z, 0–9. Mã đã được quét trước sẽ tự khớp.">
          <input autoFocus value={code} onChange={(e) => setCode(e.target.value)} placeholder="VD: SPXVN012345678" />
        </Field>
        <Field label="Đơn vị vận chuyển" hint="Bỏ trống để nhận diện theo tiền tố hoặc mẫu mã của hãng trong Master Data.">
          <select value={carrierId} onChange={(e) => setCarrierId(e.target.value)}>
            <option value="">— Tự nhận diện —</option>
            {(carriers.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
        <Field label="Kho">
          <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)}>
            <option value="">— Chưa chọn —</option>
            {(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </Field>
        <Field label="Mã đơn hàng / số đơn">
          <input value={order} onChange={(e) => setOrder(e.target.value)} placeholder="Mã đơn sàn hoặc số đơn trong ERP" />
        </Field>
        <Field label="Kênh đơn hàng">
          <select value={channel} onChange={(e) => setChannel(e.target.value)} disabled={!order}>
            <option value="">— Không rõ —</option>
            {ORDER_CHANNELS.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
        <Field label="Ghi chú" className="sm:col-span-2"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        {save.error && <div className="sm:col-span-2"><MutationError error={save.error} /></div>}
      </form>
    </Modal>
  )
}

// ---------------------------------------------------------------- detail drawer

export function ShipmentDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const qc = useQueryClient()
  const { canManage } = useWmsAccess()
  const carriers = useCarriers()
  const detail = useQuery({ queryKey: ['wms', 'shipment', id], queryFn: () => get<ShipmentDetail>(`/wms/shipments/${id}`) })
  const s = detail.data
  const [edit, setEdit] = useState<{ note: string; carrierId: string; order: string; channel: string } | null>(null)
  const [confirm, setConfirm] = useState<'cancel' | 'delete' | null>(null)
  const [reason, setReason] = useState('')
  const [adjusting, setAdjusting] = useState(false)

  const refresh = () => { void qc.invalidateQueries({ queryKey: ['wms'] }) }
  const save = useMutation({
    mutationFn: (e: NonNullable<typeof edit>) => put<Shipment>(`/wms/shipments/${id}`, {
      version: s!.version, note: e.note, carrier_id: e.carrierId || null, order_ref: e.order, order_number: e.order, order_channel: e.order ? e.channel : '',
    }),
    onSuccess: () => { setEdit(null); refresh() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })
  const cancel = useMutation({
    mutationFn: () => post(`/wms/shipments/${id}/cancel`, { version: s!.version, reason }),
    onSuccess: () => { setConfirm(null); setReason(''); refresh() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })
  const remove = useMutation({
    mutationFn: () => del(`/wms/shipments/${id}`),
    onSuccess: () => { setConfirm(null); refresh(); onClose() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })

  const editable = !!s && canManage && s.status !== 'cancelled'
  const canCancel = !!s && canManage && (s.status === 'created' || (s.status === 'scanned' && !s.handover_id))
  const canDelete = !!s && canManage && s.status === 'created' && !s.scanned_at
  const canAdjust = !!s && canManage && s.status !== 'handed_over' && !s.handover_id
  const row = (label: string, value: ReactNode) => (
    <div className="flex justify-between gap-4 border-b border-ink-100 py-1.5 text-sm"><dt className="text-ink-500">{label}</dt><dd className="text-right font-medium">{value || '—'}</dd></div>
  )

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-ink-900/30" role="dialog" aria-modal="true" aria-label="Chi tiết vận đơn" onClick={onClose}>
      <aside className="h-full w-full max-w-md overflow-y-auto bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="mb-3 flex items-start justify-between gap-2">
          <div>
            <div className="text-xs uppercase tracking-wide text-ink-500">Vận đơn</div>
            <h2 className="break-all text-lg font-bold">{s?.tracking_code ?? '…'}</h2>
          </div>
          <button className="rounded p-1 text-ink-500 hover:bg-ink-100" onClick={onClose} aria-label="Đóng"><X className="h-4 w-4" /></button>
        </div>
        {detail.isLoading && <Spinner />}
        <ErrorBox error={detail.error} onRetry={() => detail.refetch()} />
        {s && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <ShipmentStateBadge state={s.state} />
              {s.unlinked && <Badge tone="amber">Chưa gắn đơn</Badge>}
              <Badge tone="gray">{SOURCE_NAME[s.source] ?? s.source}</Badge>
            </div>
            {s.hold && <Notice tone="warning">Đang {s.state_label.toLowerCase()}: {s.hold_reason || 'không ghi lý do'}. Kiện này không quét xuất kho và không bàn giao được.</Notice>}
            {!edit && (
              <dl>
                {row('Đơn vị vận chuyển', s.carrier_name)}
                {row('Mã đơn hàng', orderLabel(s) ? <>{orderLabel(s)}{s.order_channel && <span className="ml-1 text-xs text-ink-500">({CHANNEL_LABEL[s.order_channel] ?? s.order_channel})</span>}</> : null)}
                {row('Gian hàng', s.shop)}
                {row('Kho', s.warehouse_name)}
                {row('Ngày cần xuất', s.ship_date)}
                {row('Quét xuất kho', s.scanned_at ? `${fmtDateTime(s.scanned_at)} — ${s.scanned_by_name}${s.shift_name ? ` (${s.shift_name})` : ''}` : null)}
                {row('Phiếu bàn giao', s.handover_id ? <Link className="text-brand-700 hover:underline" to={`/wms/handovers?id=${s.handover_id}`}>{s.handover_number}</Link> : null)}
                {row('Bàn giao lúc', s.handed_over_at ? fmtDateTime(s.handed_over_at) : null)}
                {row('Ghi chú', <span className="whitespace-pre-line">{s.note}</span>)}
              </dl>
            )}
            {edit && (
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate(edit) }}>
                <Field label="Đơn vị vận chuyển" hint={s.handover_id ? 'Đã nằm trong phiếu bàn giao: không đổi được.' : undefined}>
                  <select value={edit.carrierId} disabled={!!s.handover_id} onChange={(e) => setEdit({ ...edit, carrierId: e.target.value })}>
                    <option value="">— Chưa rõ —</option>
                    {(carriers.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </Field>
                <Field label="Mã đơn hàng / số đơn"><input value={edit.order} onChange={(e) => setEdit({ ...edit, order: e.target.value })} /></Field>
                <Field label="Kênh đơn hàng">
                  <select value={edit.channel} disabled={!edit.order} onChange={(e) => setEdit({ ...edit, channel: e.target.value })}>
                    <option value="">— Không rõ —</option>
                    {ORDER_CHANNELS.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </Field>
                <Field label="Ghi chú"><textarea rows={3} value={edit.note} onChange={(e) => setEdit({ ...edit, note: e.target.value })} /></Field>
                <MutationError error={save.error} />
                <div className="flex gap-2"><Button type="submit" loading={save.isPending}>Lưu</Button><Button variant="secondary" onClick={() => setEdit(null)}>Bỏ qua</Button></div>
              </form>
            )}
            {!edit && (
              <div className="flex flex-wrap gap-2">
                {editable && <Button variant="secondary" onClick={() => setEdit({ note: s.note, carrierId: s.carrier_id ?? '', order: orderLabel(s), channel: s.order_channel })}>Sửa ghi chú / liên kết đơn</Button>}
                {canAdjust && <Button variant="secondary" onClick={() => setAdjusting(true)}><ShieldAlert className="h-4 w-4" />Chặn / mở / điều chỉnh</Button>}
                {canCancel && <Button variant="secondary" onClick={() => setConfirm('cancel')}><Ban className="h-4 w-4" />Hủy vận đơn</Button>}
                {canDelete && <Button variant="danger" onClick={() => setConfirm('delete')}><Trash2 className="h-4 w-4" />Xóa</Button>}
              </div>
            )}
            {s.status === 'scanned' && s.handover_id && <Notice tone="info">Vận đơn đang nằm trong phiếu bàn giao; gỡ khỏi phiếu trước khi hủy.</Notice>}
            {s.status === 'handed_over' && <Notice tone="info">Đã bàn giao cho vận chuyển nên không còn hủy được; chỉ sửa ghi chú và liên kết đơn.</Notice>}
            {s.items.length > 0 && (
              <section aria-label="Sản phẩm của đơn">
                <h3 className="mb-1 text-sm font-semibold">Sản phẩm của đơn (dùng chung cho mọi kiện của đơn)</h3>
                <ul className="divide-y divide-ink-100 text-sm">
                  {s.items.map((i) => (
                    <li key={`${i.sku}|${i.color}|${i.size}`} className="flex justify-between gap-2 py-1.5">
                      <span><b>{i.sku}</b> · {i.name}{(i.color || i.size) && <span className="text-ink-500"> ({[i.color, i.size].filter(Boolean).join(' / ')})</span>}</span>
                      <span className="num whitespace-nowrap">× {i.quantity}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <section aria-label="Lịch sử quét">
              <h3 className="mb-1 text-sm font-semibold">Lịch sử quét</h3>
              {s.scan_logs.length === 0 ? <p className="text-sm text-ink-500">Chưa có lượt quét nào.</p> : (
                <ul className="divide-y divide-ink-100 text-sm">
                  {s.scan_logs.map((l) => (
                    <li key={l.id} className="flex items-start justify-between gap-2 py-1.5">
                      <div><ResultBadge result={l.result} />{l.reconciled && <span className="ml-1 text-xs text-ink-500">(quét trước, khớp sau)</span>}<span className="ml-2 text-ink-500">{l.by || '—'}{l.shift ? ` · ${l.shift}` : ''}</span></div>
                      <span className="num whitespace-nowrap text-ink-500">{fmtDateTime(l.at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}
        {adjusting && s && <AdjustDialog s={s} onClose={() => setAdjusting(false)} onDone={() => { setAdjusting(false); refresh() }} />}
        <Modal open={confirm === 'cancel'} title="Hủy vận đơn" onClose={() => setConfirm(null)}
          footer={<><Button variant="secondary" onClick={() => setConfirm(null)}>Không hủy</Button><Button variant="danger" loading={cancel.isPending} onClick={() => cancel.mutate()}>Xác nhận hủy</Button></>}>
          <div className="space-y-3 text-sm">
            <p>Vận đơn <b>{s?.tracking_code}</b> chuyển sang <b>Đã hủy</b>. Lịch sử quét được giữ lại; vận đơn đã hủy không thể mở lại hay xuất kho.</p>
            <Field label="Lý do (không bắt buộc)"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
            <MutationError error={cancel.error} />
          </div>
        </Modal>
        <Modal open={confirm === 'delete'} title="Xóa vận đơn" onClose={() => setConfirm(null)}
          footer={<><Button variant="secondary" onClick={() => setConfirm(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>Xóa vĩnh viễn</Button></>}>
          <div className="space-y-3 text-sm">
            <p>Xóa vĩnh viễn vận đơn <b>{s?.tracking_code}</b>. Chỉ vận đơn mới tạo và chưa từng quét mới xóa được; không thể hoàn tác.</p>
            <MutationError error={remove.error} />
          </div>
        </Modal>
      </aside>
    </div>
  )
}

function AdjustDialog({ s, onClose, onDone }: { s: Shipment; onClose: () => void; onDone: () => void }) {
  const targets = [
    ...(s.scanned_at ? [{ id: 'scanned', name: 'Mở lại: coi là đã tít (giữ lượt quét)' }] : [{ id: 'awaiting_scan', name: 'Mở lại: chờ quét' }]),
    { id: 'blocked', name: 'Chặn xuất kho' }, { id: 'review', name: 'Cần kiểm tra' }, { id: 'cancelled', name: 'Hủy vận đơn' },
  ]
  const [target, setTarget] = useState(s.hold || s.status === 'cancelled' ? targets[0].id : 'blocked')
  const [reason, setReason] = useState('')
  const save = useMutation({
    mutationFn: () => post(`/wms/shipments/${s.id}/adjust`, { version: s.version, target, reason }),
    onSuccess: onDone,
  })
  return (
    <Modal open title={`Điều chỉnh ${s.tracking_code}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} disabled={reason.trim().length < 8} onClick={() => save.mutate()}>Lưu điều chỉnh</Button></>}>
      <div className="space-y-3 text-sm">
        <Field label="Trạng thái mới"><select value={target} onChange={(e) => setTarget(e.target.value)}>{targets.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></Field>
        <Field label="Lý do (ít nhất 8 ký tự) *" hint="Được lưu trong ghi chú và nhật ký hệ thống. Lịch sử quét không bao giờ bị xóa."><textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <MutationError error={save.error} />
      </div>
    </Modal>
  )
}
