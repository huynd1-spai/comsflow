// The order table shared by "Gối lệnh sản xuất", "Lịch sử & giao nhận" and "Lệnh đã xóa".
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Eye, Pencil, RotateCcw, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { ApiError, post } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { STATUSES, matches, type Order } from './production-model'
import { DeliveryBadge, ExportButtons, PriorityBadge, Progress, usePermissions } from './production-parts'
import { OrderActionModal, OrderDetailModal, type OrderActionName } from './production-order-detail'
import { OrderFormModal } from './production-order-form'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Table, Tabs, Td, toastResult, CopyButton, ActionMenu, Select, toOptions } from './ui'
import { useListState } from '../lib/listState'

const eligible = (o: Order) => !o.deleted_at && !o.cancelled && !o.closure && o.totals.pending > 0 && (!!o.confirmation || (o.legacy && o.status !== 'Nháp'))

export function OrderList({ orders, mode, openId, onOpen }: { orders: Order[]; mode: 'orders' | 'history' | 'deleted'; openId: string | null; onOpen: (id: string | null) => void }) {
  const perms = usePermissions()
  const [kept, keep] = useListState({ q: '', delivery: '', status: '', supplier: '' })
  const { q: search, delivery, status, supplier } = kept
  const setSearch = (v: string) => keep({ q: v })
  const setDelivery = (v: string) => keep({ delivery: v })
  const [checked, setChecked] = useState<string[]>([])
  const [bulk, setBulk] = useState<Order[] | null>(null)
  const [editing, setEditing] = useState<Order | null>(null)
  const [action, setAction] = useState<{ order: Order; name: OrderActionName } | null>(null)
  const setFlash = toastResult
  const archived = mode === 'deleted'
  const batch = mode === 'orders' && perms.order

  // every filter but the status tabs, so each tab can say how many orders it holds
  const matching = useMemo(() => orders.filter((o) =>
    (!search || matches([o.code, o.supplier, o.requested_by, o.deleted_reason, ...o.lines.map((l) => `${l.sku} ${l.color}`)].join(' '), search)) &&
    (!supplier || o.supplier === supplier) &&
    (!delivery || (delivery === 'pending' && o.totals.pending > 0) || (delivery === 'done' && !o.cancelled && !o.totals.pending) || (delivery === 'cancelled' && o.cancelled))), [orders, search, delivery, supplier])
  const rows = useMemo(() => matching.filter((o) => !status || o.status === status), [matching, status])
  const suppliers = useMemo(() => [...new Set(orders.map((o) => o.supplier))].sort(), [orders])
  const picked = rows.filter((o) => checked.includes(o.id) && eligible(o))
  const pendingOf = (o: Order) => (archived ? o.pending_at_deletion ?? o.totals.pending : o.totals.pending)
  const sum = (f: (o: Order) => number) => orders.reduce((n, o) => n + f(o), 0)

  return (
    <div className="space-y-4">
      <section aria-label="Tổng hợp lệnh" className="flex flex-wrap gap-x-7 gap-y-1 rounded-xl border border-ink-100 bg-white px-4 py-3 text-[13.5px] text-ink-500 shadow-sm">
        <span>Lệnh <b className="text-ink-900">{fmtNum(orders.length)}</b></span>
        <span>Đã đặt <b className="text-ink-900">{fmtNum(sum((o) => o.totals.placed))}</b></span>
        <span>Đã nhận <b className="text-ink-900">{fmtNum(sum((o) => o.totals.received))}</b></span>
        <span>Còn chờ <b className="text-ink-900">{fmtNum(sum(pendingOf))}</b></span>
        <span>Quá hạn <b className={orders.some((o) => o.overdue) ? 'text-danger' : 'text-ink-900'}>{fmtNum(orders.filter((o) => o.overdue).length)}</b></span>
      </section>
      <Tabs label="Trạng thái lệnh" value={status} onChange={(v) => keep({ status: v })} tabs={['', ...STATUSES].map((v) => [v, <>{v || 'Tất cả'}<b className="ml-1.5 rounded-full bg-muted px-1.5 text-xs font-semibold text-ink-700">{matching.filter((o) => !v || o.status === v).length}</b></>])} />
      <div className="flex flex-wrap items-center gap-2">
        <input type="search" className="!w-full sm:!w-72" aria-label="Tìm mã lệnh, mã SP, màu, xưởng (không cần dấu)" placeholder="Tìm mã lệnh, mã SP, màu, xưởng" value={search} onChange={(e) => setSearch(e.target.value)} />
        <Select prefix="Xưởng" search value={supplier} onChange={(v) => keep({ supplier: v })} options={toOptions(suppliers, 'Tất cả')} />
        <Select prefix="Giao hàng" value={delivery} onChange={setDelivery} options={[{ value: '', label: 'Tất cả' }, { value: 'pending', label: 'Chưa giao đủ' }, { value: 'done', label: 'Đã giao đủ / vượt' }, { value: 'cancelled', label: 'Đã hủy phần còn lại' }]} />
        <span className="ml-auto" />
        <ExportButtons kind={archived ? 'archived' : 'orders'} query={{ search, delivery, status, supplier }} />
      </div>
      <Card padded={false}>
        {batch && picked.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 rounded-t-xl border-b border-ink-100 bg-brand-50 px-4 py-2 text-sm">
            <b>Đã chọn {picked.length} lệnh</b>
            <Button size="sm" variant="secondary" disabled={picked.length > 200} onClick={() => setBulk(picked)}>Đổi trạng thái hàng loạt</Button>
            <Button size="sm" variant="ghost" onClick={() => setChecked([])}>Bỏ chọn</Button>
            {picked.length > 200 && <span className="text-xs text-danger">Tối đa 200 lệnh/lần.</span>}
          </div>
        )}
        {rows.length === 0 ? <div className="p-4"><Empty>{archived ? 'Chưa có lệnh đã xóa phù hợp.' : 'Chưa có lệnh phù hợp. Tạo lệnh mới hoặc dùng "Lên lệnh nhanh" ở trang Đề xuất gối hàng.'}</Empty></div> : (
          <Table stack head={[...(batch ? [{ label: <input type="checkbox" aria-label="Chọn tất cả lệnh đổi được trạng thái" checked={rows.some(eligible) && rows.filter(eligible).every((o) => checked.includes(o.id))} disabled={!rows.some(eligible)} onChange={(e) => setChecked(e.target.checked ? rows.filter(eligible).map((o) => o.id) : [])} /> }] : []),
            { label: 'Lệnh' }, { label: 'Xưởng' }, { label: 'Đã nhận / đặt', className: 'w-[18%]' }, { label: 'Còn chờ', right: true }, { label: 'Đạt QC', right: true }, { label: 'Hẹn giao · ưu tiên' }, { label: 'Trạng thái' }, ...(archived ? [{ label: 'Lý do xóa' }] : []), { label: 'Thao tác', right: true }]}
            className="[&_td]:px-2.5 [&_th]:px-2.5">
            {rows.map((o) => (
              <tr key={o.id}>
                {batch && <Td className="cell-full"><label className="flex items-center gap-2"><input type="checkbox" aria-label={`Chọn lệnh ${o.code}`} disabled={!eligible(o)} title={eligible(o) ? undefined : 'Lệnh nháp chưa xác nhận, đã hủy, đã chốt hoặc giao đủ không đổi trạng thái hàng loạt được.'} checked={checked.includes(o.id) && eligible(o)} onChange={(e) => setChecked((c) => (e.target.checked ? [...c, o.id] : c.filter((x) => x !== o.id)))} /><span className="text-xs text-ink-500 md:hidden">{eligible(o) ? 'Chọn để đổi trạng thái' : 'Không đổi hàng loạt được'}</span></label></Td>}
                <Td className="cell-full min-w-40"><div className="max-md:pr-12"><div className="flex items-center gap-1"><button type="button" className="whitespace-nowrap font-bold text-brand-800 hover:underline" onClick={() => onOpen(o.id)}>{o.code}</button><CopyButton value={o.code} label="mã lệnh" /></div><div className="max-w-52 truncate text-xs text-ink-500">{[...new Set(o.lines.map((l) => l.sku))].join(', ')} · lập {fmtDate(o.date)}</div></div></Td>
                <Td label="Xưởng · người đặt" className="min-w-32">{o.supplier}<div className="text-xs text-ink-500">{o.requested_by}</div></Td>
                <Td label="Đã nhận / đặt" className="min-w-36"><div className="whitespace-nowrap"><b>{fmtNum(o.totals.received)}</b> <span className="text-ink-500">/ {fmtNum(o.totals.placed)}</span></div><Progress percent={o.totals.percent} /></Td>
                <Td right label="Còn chờ" className="font-semibold">{fmtNum(pendingOf(o))}</Td>
                <Td right label="Đạt QC" className="whitespace-nowrap">{o.quality.assessed ? fmtNum(o.quality.accepted) : <span className="text-ink-500">Chưa kiểm</span>}{o.quality.rework_open > 0 && <div className="text-[11px] text-ink-500">chờ sửa {fmtNum(o.quality.rework_open)}</div>}</Td>
                <Td label="Hẹn giao" className="whitespace-nowrap">{o.delivery ? fmtDate(o.delivery) : <span className="text-ink-500">Chưa hẹn</span>}{o.overdue && <div><Badge tone="red">Quá hạn</Badge></div>}<div className="mt-1"><PriorityBadge value={o.priority} /></div></Td>
                <Td label="Trạng thái"><DeliveryBadge status={o.totals.delivery_status} cancelled={o.cancelled} /><div className="mt-1 max-w-52 text-xs text-ink-500 max-md:max-w-none">{o.stage} · nội bộ: {o.status}{o.legacy && ' · dữ liệu cũ'}</div></Td>
                {archived && <Td label="Lý do xóa" className="max-w-52 text-xs">{o.deleted_reason}<div className="text-ink-500">{o.deleted_by}</div></Td>}
                <Td right className="cell-corner"><ActionMenu label={`Thao tác với lệnh ${o.code}`} actions={[
                  { label: 'Xem chi tiết', icon: Eye, onSelect: () => onOpen(o.id) },
                  !archived && !o.closure && perms.order && { label: 'Sửa lệnh', icon: Pencil, onSelect: () => setEditing(o) },
                  !archived && !o.closure && perms.archive && { label: 'Xóa mềm', icon: Trash2, danger: true, onSelect: () => setAction({ order: o, name: 'delete' }) },
                  archived && perms.archive && { label: 'Khôi phục', icon: RotateCcw, onSelect: () => setAction({ order: o, name: 'restore' }) },
                ]} /></Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      {openId && !editing && <OrderDetailModal id={openId} onClose={() => onOpen(null)} onEdit={(o) => { onOpen(null); setEditing(o) }} />}
      {editing && <OrderFormModal order={editing} onClose={() => setEditing(null)} onSaved={(o) => { setEditing(null); setFlash(`Đã lưu lệnh ${o.code} và nhật ký chỉnh sửa.`) }} />}
      {action && <OrderActionModal order={action.order} action={action.name} onClose={() => setAction(null)} onDone={(o) => { setAction(null); setFlash(`Đã cập nhật lệnh ${o.code} và lưu nhật ký.`) }} />}
      {bulk && <BulkStatusModal orders={bulk} onClose={() => setBulk(null)} onDone={(text) => { setBulk(null); setChecked([]); setFlash(text) }} />}
    </div>
  )
}

function BulkStatusModal({ orders, onClose, onDone }: { orders: Order[]; onClose: () => void; onDone: (msg: string) => void }) {
  const qc = useQueryClient()
  const [status, setStatus] = useState<string>('Đang sản xuất')
  const [reason, setReason] = useState('')
  const run = useMutation({
    mutationFn: () => post<{ changed: number; unchanged: number }>('/production/orders/bulk-status', { orders: orders.map((o) => ({ id: o.id, version: o.version })), status, reason: reason.trim() }),
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['production'] }); onDone(`Đã đổi trạng thái ${r.changed} lệnh; ${r.unchanged} lệnh vốn đã đúng trạng thái.`) },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  return (
    <Modal open wide title={`Đổi trạng thái ${orders.length} lệnh`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={reason.trim().length < 3} loading={run.isPending} onClick={() => run.mutate()}>Xác nhận đổi trạng thái</Button></>}>
      <div className="space-y-3 text-sm">
        <Notice tone="info">Chỉ đổi trạng thái nội bộ (không gửi tin cho xưởng). Hoặc đổi được tất cả, hoặc không lệnh nào đổi.</Notice>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Trạng thái mới"><select value={status} onChange={(e) => setStatus(e.target.value)}>{STATUSES.filter((s) => s !== 'Nháp').map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Lý do (bắt buộc)"><input value={reason} maxLength={450} onChange={(e) => setReason(e.target.value)} /></Field>
        </div>
        <ul className="max-h-56 divide-y divide-ink-100 overflow-y-auto rounded-lg border border-ink-100">{orders.map((o) => <li key={o.id} className="flex justify-between gap-2 px-3 py-1.5"><b>{o.code}</b><span>{o.status} → {status}</span></li>)}</ul>
        <ErrorBox error={run.error} />
      </div>
    </Modal>
  )
}
