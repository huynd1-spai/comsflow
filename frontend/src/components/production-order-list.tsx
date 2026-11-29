// The order table shared by "Gối lệnh sản xuất", "Lịch sử & giao nhận" and "Lệnh đã xóa".
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Eye, Pencil, RotateCcw, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { ApiError, post } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { PRIORITIES, STATUSES, matches, type Order } from './production-model'
import { DeliveryBadge, ExportButtons, PriorityBadge, Progress, usePermissions } from './production-parts'
import { OrderActionModal, OrderDetailModal, type OrderActionName } from './production-order-detail'
import { OrderFormModal } from './production-order-form'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Stat, Table, Td } from './ui'

const eligible = (o: Order) => !o.deleted_at && !o.cancelled && !o.closure && o.totals.pending > 0 && (!!o.confirmation || (o.legacy && o.status !== 'Nháp'))

export function OrderList({ orders, mode, openId, onOpen }: { orders: Order[]; mode: 'orders' | 'history' | 'deleted'; openId: string | null; onOpen: (id: string | null) => void }) {
  const perms = usePermissions()
  const [search, setSearch] = useState('')
  const [delivery, setDelivery] = useState('')
  const [checked, setChecked] = useState<string[]>([])
  const [bulk, setBulk] = useState<Order[] | null>(null)
  const [editing, setEditing] = useState<Order | null>(null)
  const [action, setAction] = useState<{ order: Order; name: OrderActionName } | null>(null)
  const [flash, setFlash] = useState('')
  const archived = mode === 'deleted'
  const batch = mode === 'orders' && perms.order

  const rows = useMemo(() => orders.filter((o) =>
    (!search || matches([o.code, o.supplier, o.requested_by, o.deleted_reason, ...o.lines.map((l) => `${l.sku} ${l.color}`)].join(' '), search)) &&
    (!delivery || (delivery === 'pending' && o.totals.pending > 0) || (delivery === 'done' && !o.cancelled && !o.totals.pending) || (delivery === 'cancelled' && o.cancelled))), [orders, search, delivery])
  const picked = rows.filter((o) => checked.includes(o.id) && eligible(o))
  const pendingOf = (o: Order) => (archived ? o.pending_at_deletion ?? o.totals.pending : o.totals.pending)
  const sum = (f: (o: Order) => number) => orders.reduce((n, o) => n + f(o), 0)

  return (
    <div className="space-y-4">
      <section aria-label="Tổng hợp lệnh" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Lệnh" value={fmtNum(orders.length)} />
        <Stat label="Đã đặt" value={fmtNum(sum((o) => o.totals.placed))} />
        <Stat label="Đã nhận" value={fmtNum(sum((o) => o.totals.received))} />
        <Stat label="Còn chờ" value={fmtNum(sum(pendingOf))} sub={`${orders.filter((o) => o.overdue).length} lệnh quá hạn`} />
      </section>
      {flash && <Notice tone="success">{flash}</Notice>}
      <Card padded={false}>
        <div className="flex flex-wrap items-end gap-3 p-4 pb-2">
          <Field label="Tìm mã lệnh, mã SP, màu, xưởng (không cần dấu)" className="min-w-[14rem] flex-1"><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></Field>
          <Field label="Trạng thái giao hàng" className="min-w-[12rem]"><select value={delivery} onChange={(e) => setDelivery(e.target.value)}>
            <option value="">Tất cả</option><option value="pending">Chưa giao đủ</option><option value="done">Đã giao đủ / vượt</option><option value="cancelled">Đã hủy phần còn lại</option></select></Field>
          <ExportButtons kind={archived ? 'archived' : 'orders'} query={{ search, delivery }} />
        </div>
        {batch && (
          <div className="flex flex-wrap items-center gap-2 border-y border-ink-100 bg-ink-50 px-4 py-2 text-sm">
            <b>Đã chọn {picked.length} lệnh đang xem</b>
            <Button size="sm" variant="secondary" disabled={!picked.length || picked.length > 200} onClick={() => setBulk(picked)}>Đổi trạng thái hàng loạt</Button>
            <Button size="sm" variant="ghost" disabled={!checked.length} onClick={() => setChecked([])}>Bỏ chọn</Button>
            <span className="text-xs text-ink-500">Tối đa 200 lệnh/lần; lệnh nháp chưa xác nhận, đã hủy, đã chốt hoặc giao đủ không chọn được.</span>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2 px-4 py-2 text-xs text-ink-500">Mức ưu tiên: {PRIORITIES.map((p) => <PriorityBadge key={p} value={p} />)}</div>
        {rows.length === 0 ? <div className="p-4"><Empty>{archived ? 'Chưa có lệnh đã xóa phù hợp.' : 'Chưa có lệnh phù hợp. Tạo lệnh mới hoặc dùng "Lên lệnh nhanh" ở trang Dự kiến sản xuất.'}</Empty></div> : (
          <Table head={[...(batch ? [{ label: ' ' }] : []), { label: 'Mã lệnh' }, { label: 'Ưu tiên' }, { label: 'Ngày lập' }, { label: 'Nhà xưởng' }, { label: 'Hẹn giao' }, { label: 'Đặt', right: true }, { label: 'Nhận', right: true }, { label: 'Còn chờ', right: true }, { label: 'Tiến độ giao' }, { label: 'Đạt QC', right: true }, { label: 'Giao hàng' }, { label: 'Giai đoạn' }, { label: archived ? 'Lý do xóa' : 'Người đặt' }, { label: 'Thao tác', right: true }]}>
            {rows.map((o) => (
              <tr key={o.id}>
                {batch && <Td><input type="checkbox" aria-label={`Chọn lệnh ${o.code}`} disabled={!eligible(o)} checked={checked.includes(o.id) && eligible(o)} onChange={(e) => setChecked((c) => (e.target.checked ? [...c, o.id] : c.filter((x) => x !== o.id)))} /></Td>}
                <Td><button type="button" className="whitespace-nowrap font-semibold text-brand-700 hover:underline" onClick={() => onOpen(o.id)}>{o.code}</button><div className="max-w-52 truncate text-xs text-ink-500">{[...new Set(o.lines.map((l) => l.sku))].join(', ')}</div></Td>
                <Td><PriorityBadge value={o.priority} /></Td>
                <Td className="whitespace-nowrap">{fmtDate(o.date)}</Td><Td>{o.supplier}</Td>
                <Td className="whitespace-nowrap">{o.delivery ? fmtDate(o.delivery) : <span className="text-ink-300">Chưa hẹn</span>}{o.overdue && <div><Badge tone="red">Quá hạn</Badge></div>}</Td>
                <Td right>{fmtNum(o.totals.placed)}</Td><Td right>{fmtNum(o.totals.received)}</Td><Td right className="font-semibold">{fmtNum(pendingOf(o))}</Td>
                <Td><Progress percent={o.totals.percent} /></Td>
                <Td right className="whitespace-nowrap">{o.quality.assessed ? fmtNum(o.quality.accepted) : <span className="text-ink-500">Chưa kiểm</span>}{o.quality.rework_open > 0 && <div className="text-[11px] text-ink-500">chờ sửa {fmtNum(o.quality.rework_open)}</div>}</Td>
                <Td><DeliveryBadge status={o.totals.delivery_status} cancelled={o.cancelled} /></Td>
                <Td className="whitespace-nowrap">{o.stage}<div className="text-[11px] text-ink-500">Nội bộ: {o.status}{o.legacy && ' · dữ liệu cũ'}</div></Td>
                <Td className="max-w-52 text-xs">{archived ? <>{o.deleted_reason}<div className="text-ink-500">{o.deleted_by}</div></> : o.requested_by}</Td>
                <Td right><span className="inline-flex gap-1">
                  <Button size="sm" variant="ghost" aria-label={`Chi tiết ${o.code}`} onClick={() => onOpen(o.id)}><Eye className="h-4 w-4" /></Button>
                  {!archived && !o.closure && perms.order && <Button size="sm" variant="ghost" aria-label={`Sửa ${o.code}`} onClick={() => setEditing(o)}><Pencil className="h-4 w-4" /></Button>}
                  {!archived && !o.closure && perms.archive && <Button size="sm" variant="ghost" aria-label={`Xóa mềm ${o.code}`} onClick={() => setAction({ order: o, name: 'delete' })}><Trash2 className="h-4 w-4 text-rose-600" /></Button>}
                  {archived && perms.archive && <Button size="sm" variant="secondary" onClick={() => setAction({ order: o, name: 'restore' })}><RotateCcw className="h-4 w-4" />Khôi phục</Button>}
                </span></Td>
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
