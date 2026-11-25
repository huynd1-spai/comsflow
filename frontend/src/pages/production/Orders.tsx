import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, CalendarClock, Eye, Factory, Lock, PackageCheck, Pencil, Plus, Rocket, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { OrderFormModal } from '../../components/production-order-form'
import { OrderStatusBadge, ReadOnlyNotice, useCanWrite } from '../../components/production-parts'
import {
  EVENT_LABEL, ORDER_STATUS_LABEL, ORDER_STATUSES, fmtDateTime,
  type OrderList, type OrderStatus, type ProductionOrder,
} from '../../components/production-model'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { ApiError, del, get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

const ACTIONS: Record<string, { label: string; icon: typeof Ban; variant: 'primary' | 'secondary' | 'danger'; title: string; body: string[]; reason?: boolean }> = {
  issued: { label: 'Phát hành', icon: Rocket, variant: 'primary', title: 'Phát hành lệnh sản xuất',
    body: ['Lệnh chuyển từ Nháp sang Đã phát hành: gửi cho nhà cung cấp và tính vào "hàng đang về" trong Dự kiến sản xuất.', 'Sau khi phát hành không sửa được sản phẩm / số lượng nữa, chỉ điều chỉnh hạn giao và ghi chú (có lưu lịch sử). Cần có NCC và hạn giao.'] },
  in_production: { label: 'Bắt đầu sản xuất', icon: Factory, variant: 'primary', title: 'Đánh dấu đang sản xuất', body: ['Chỉ đổi trạng thái để theo dõi; không ảnh hưởng tồn kho. Có thể nhập hàng về từ trạng thái này.'] },
  closed: { label: 'Đóng lệnh', icon: Lock, variant: 'primary', title: 'Đóng lệnh sản xuất',
    body: ['Lệnh được đóng, không nhận thêm hàng. Số lượng còn thiếu (nếu có) sẽ không còn tính là hàng đang về; lịch sử nhập hàng được giữ nguyên.', 'Không mở lại được lệnh đã đóng.'] },
  cancelled: { label: 'Hủy', icon: Ban, variant: 'danger', title: 'Hủy lệnh sản xuất', reason: true,
    body: ['Lệnh chuyển sang Đã hủy và không còn tính là hàng đang về.', 'Lịch sử lệnh được giữ lại (không xóa); lệnh đã hủy không sửa, không mở lại được.', 'Chỉ hủy được khi chưa nhập hàng về; nếu đã nhập một phần hãy Đóng lệnh.'] },
}

export default function ProductionOrders() {
  const qc = useQueryClient()
  const canWrite = useCanWrite()
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [overdueOnly, setOverdueOnly] = useState(false)
  const [form, setForm] = useState<{ order: ProductionOrder | null } | null>(null)
  const [viewId, setViewId] = useState<string | null>(null)
  const [act, setAct] = useState<{ order: ProductionOrder; to: string } | null>(null)
  const [reason, setReason] = useState('')
  const [amend, setAmend] = useState<ProductionOrder | null>(null)
  const [delTarget, setDelTarget] = useState<ProductionOrder | null>(null)
  const [flash, setFlash] = useState<string | null>(null)

  const list = useQuery({
    queryKey: ['production', 'orders', status, q, overdueOnly],
    queryFn: () => get<OrderList>('/production/orders', { status: status || undefined, q: q.trim() || undefined, overdue_only: overdueOnly || undefined }),
  })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['production'] }) }

  const change = useMutation({
    mutationFn: ({ order, to }: { order: ProductionOrder; to: string }) => post<ProductionOrder>(`/production/orders/${order.id}/status`, { status: to, version: order.version, reason: reason.trim() }),
    onSuccess: (o) => { setAct(null); setReason(''); setFlash(`Lệnh ${o.number} đã chuyển sang "${ORDER_STATUS_LABEL[o.status]}".`); refresh() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })
  const remove = useMutation({
    mutationFn: (o: ProductionOrder) => del(`/production/orders/${o.id}`),
    onSuccess: (_r, o) => { setDelTarget(null); setFlash(`Đã xóa lệnh nháp ${o.number}.`); refresh() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })

  const rows = list.data?.items ?? []
  const open = rows.filter((o) => ['issued', 'in_production', 'partially_received'].includes(o.status))

  return (
    <>
      <PageHeader title="Gói lệnh sản xuất" subtitle="Lệnh đặt hàng sản xuất gửi nhà cung cấp / xưởng: Nháp → Phát hành → Đang sản xuất → Nhận hàng → Đóng."
        actions={canWrite ? <Button onClick={() => setForm({ order: null })}><Plus className="h-4 w-4" />Tạo lệnh</Button> : undefined} />
      <div className="space-y-4">
        <ReadOnlyNotice />
        {flash && <Notice tone="success">{flash}</Notice>}
        <section aria-label="Tổng hợp lệnh" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Lệnh đang mở" value={open.length} sub="Đã phát hành / đang SX / nhận một phần" />
          <Stat label="Giá trị còn phải nhận" value={fmtVnd(list.data?.open_value ?? 0)} sub="Theo đơn giá thỏa thuận" />
          <Stat label="Quá hạn giao" value={rows.filter((o) => o.overdue).length} tone={rows.some((o) => o.overdue) ? 'bad' : 'neutral'} />
          <Stat label="Lệnh nháp" value={rows.filter((o) => o.status === 'draft').length} />
        </section>

        <Card>
          <div className="flex flex-wrap items-end gap-3">
            <label className="field block min-w-[11rem]"><span>Trạng thái</span>
              <select value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">Tất cả</option>
                {ORDER_STATUSES.map((s) => <option key={s} value={s}>{ORDER_STATUS_LABEL[s]}</option>)}
              </select></label>
            <label className="field block min-w-[12rem] flex-1"><span>Tìm số lệnh, NCC, mã sản phẩm</span>
              <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="VD: PO-2026 hoặc MIU88" /></label>
            <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={overdueOnly} onChange={(e) => setOverdueOnly(e.target.checked)} />Chỉ lệnh quá hạn</label>
          </div>
        </Card>

        <ErrorBox error={list.error} onRetry={() => list.refetch()} />
        {list.isLoading && <Spinner />}
        {list.data && (
          <Card padded={false}>
            {rows.length === 0 ? <div className="p-4"><Empty>Chưa có lệnh sản xuất nào. Tạo lệnh mới hoặc dùng "Tạo lệnh từ gợi ý" ở trang Dự kiến sản xuất.</Empty></div> : (
              <Table head={[{ label: 'Số lệnh' }, { label: 'Nhà cung cấp' }, { label: 'Hạn giao' }, { label: 'Đặt / Nhận', right: true }, { label: 'Giá trị', right: true }, { label: 'Trạng thái' }, { label: 'Thao tác', right: true }]}>
                {rows.map((o) => (
                  <tr key={o.id}>
                    <Td><button className="font-medium text-brand-700 hover:underline" onClick={() => setViewId(o.id)}>{o.number}</button>
                      <div className="text-xs text-ink-500">{o.lines.map((l) => l.product_code).join(', ')}</div></Td>
                    <Td>{o.supplier_name ?? <span className="text-ink-300">Chưa chọn</span>}<div className="text-xs text-ink-500">{o.warehouse_name ?? ''}</div></Td>
                    <Td>{fmtDate(o.due_date)}{o.overdue && <div><Badge tone="red">Trễ {o.days_overdue} ngày</Badge></div>}</Td>
                    <Td right>{fmtNum(o.qty_ordered)} / {fmtNum(o.qty_received)}</Td>
                    <Td right>{fmtVnd(o.totals.ordered)}</Td>
                    <Td><OrderStatusBadge status={o.status} /></Td>
                    <Td right>
                      <div className="flex flex-wrap justify-end gap-1">
                        <Button size="sm" variant="ghost" aria-label={`Xem ${o.number}`} onClick={() => setViewId(o.id)}><Eye className="h-4 w-4" /></Button>
                        {canWrite && o.editable && <Button size="sm" variant="ghost" aria-label={`Sửa ${o.number}`} onClick={() => setForm({ order: o })}><Pencil className="h-4 w-4" /></Button>}
                        {canWrite && o.can_amend && <Button size="sm" variant="ghost" aria-label={`Điều chỉnh hạn giao ${o.number}`} onClick={() => setAmend(o)}><CalendarClock className="h-4 w-4" /></Button>}
                        {canWrite && o.can_receive && <Link to={`/production/receipts?order=${o.id}`} className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-ink-700 hover:bg-ink-100"><PackageCheck className="h-4 w-4" />Nhập hàng</Link>}
                        {canWrite && o.next_statuses.map((s) => { const a = ACTIONS[s]; const Icon = a.icon
                          return <Button key={s} size="sm" variant={s === 'cancelled' ? 'ghost' : 'secondary'} onClick={() => { change.reset(); setReason(''); setAct({ order: o, to: s }) }}><Icon className="h-4 w-4" />{a.label}</Button> })}
                        {canWrite && o.editable && <Button size="sm" variant="ghost" aria-label={`Xóa ${o.number}`} onClick={() => { remove.reset(); setDelTarget(o) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>}
                      </div>
                    </Td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
        )}
      </div>

      {form && <OrderFormModal order={form.order} onClose={() => setForm(null)} onSaved={(o, created) => { setForm(null); setFlash(`Đã ${created ? 'tạo' : 'lưu'} lệnh ${o.number} (${ORDER_STATUS_LABEL[o.status]}).`) }} />}
      {viewId && <OrderDetail id={viewId} onClose={() => setViewId(null)} />}
      {amend && <AmendModal order={amend} onClose={() => setAmend(null)} onSaved={(o) => { setAmend(null); setFlash(`Đã điều chỉnh lệnh ${o.number}; thay đổi được ghi vào lịch sử lệnh.`); refresh() }} />}

      <Modal open={!!act} title={act ? `${ACTIONS[act.to].title} ${act.order.number}` : ''} onClose={() => setAct(null)}
        footer={act && <><Button variant="secondary" onClick={() => setAct(null)}>Không</Button>
          <Button variant={ACTIONS[act.to].variant} loading={change.isPending} onClick={() => change.mutate({ order: act.order, to: act.to })}>{ACTIONS[act.to].label}</Button></>}>
        {act && <div className="space-y-3 text-sm">
          {ACTIONS[act.to].body.map((t) => <p key={t}>{t}</p>)}
          {ACTIONS[act.to].reason && <label className="field block"><span>Lý do (lưu vào lịch sử)</span><input value={reason} onChange={(e) => setReason(e.target.value)} /></label>}
          <ErrorBox error={change.error} />
        </div>}
      </Modal>

      <Modal open={!!delTarget} title={`Xóa lệnh nháp ${delTarget?.number ?? ''}`} onClose={() => setDelTarget(null)}
        footer={<><Button variant="secondary" onClick={() => setDelTarget(null)}>Không xóa</Button><Button variant="danger" loading={remove.isPending} onClick={() => delTarget && remove.mutate(delTarget)}>Xóa lệnh nháp</Button></>}>
        <div className="space-y-2 text-sm"><p>Lệnh Nháp và các dòng sản phẩm của nó sẽ bị xóa hẳn. Chưa có gì được phát hành nên không ảnh hưởng tồn kho hay lịch sử nhập hàng.</p>
          <p className="text-ink-500">Lệnh đã phát hành không xóa được; hãy Hủy hoặc Đóng để giữ lịch sử.</p><ErrorBox error={remove.error} /></div>
      </Modal>
    </>
  )
}

function OrderDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['production', 'order', id], queryFn: () => get<ProductionOrder>(`/production/orders/${id}`) })
  const o = q.data
  return (
    <Modal open wide title={o ? `Lệnh ${o.number}` : 'Lệnh sản xuất'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} />
      {o && (
        <div className="space-y-5 text-sm">
          <div className="grid gap-3 sm:grid-cols-3">
            <div><div className="text-xs text-ink-500">Trạng thái</div><OrderStatusBadge status={o.status} /> {o.overdue && <Badge tone="red">Trễ {o.days_overdue} ngày</Badge>}</div>
            <div><div className="text-xs text-ink-500">Nhà cung cấp</div>{o.supplier_name ?? '—'}</div>
            <div><div className="text-xs text-ink-500">Kho nhận</div>{o.warehouse_name ?? '—'}</div>
            <div><div className="text-xs text-ink-500">Bắt đầu dự kiến</div>{fmtDate(o.planned_start)}</div>
            <div><div className="text-xs text-ink-500">Hạn giao</div>{fmtDate(o.due_date)}</div>
            <div><div className="text-xs text-ink-500">Ngày hoàn tất</div>{fmtDate(o.completed_on)}</div>
          </div>
          {o.note && <p className="rounded-lg bg-ink-50 p-3">{o.note}</p>}
          <Table head={[{ label: 'Sản phẩm' }, { label: 'Đặt', right: true }, { label: 'Đã nhận', right: true }, { label: 'Lỗi', right: true }, { label: 'Còn lại', right: true }, { label: 'Đơn giá', right: true }, { label: 'Thành tiền', right: true }]}>
            {o.lines.map((l) => <tr key={l.id}><Td>{l.product_code}{l.variation && <span className="text-ink-500"> · {l.variation}</span>}{l.note && <div className="text-xs text-ink-500">{l.note}</div>}</Td>
              <Td right>{fmtNum(l.qty_ordered)}</Td><Td right>{fmtNum(l.qty_received)}</Td><Td right>{fmtNum(l.qty_rejected)}</Td><Td right>{fmtNum(l.qty_remaining)}</Td><Td right>{fmtVnd(l.unit_cost)}</Td><Td right>{fmtVnd(l.amount)}</Td></tr>)}
          </Table>
          <div className="grid grid-cols-3 gap-3 text-right"><div><div className="text-xs text-ink-500">Giá trị đặt</div><b className="num">{fmtVnd(o.totals.ordered)}</b></div>
            <div><div className="text-xs text-ink-500">Đã nhận</div><b className="num">{fmtVnd(o.totals.received)}</b></div><div><div className="text-xs text-ink-500">Còn phải nhận</div><b className="num">{fmtVnd(o.totals.expected)}</b></div></div>
          {!!o.receipts?.length && <div><h4 className="mb-1 font-semibold">Phiếu nhập hàng</h4><ul className="divide-y divide-ink-100 rounded-lg border border-ink-100">
            {o.receipts.map((r) => <li key={r.id} className="flex flex-wrap justify-between gap-2 px-3 py-2"><span><b>{r.number}</b> · {fmtDateTime(r.received_at)} {r.status === 'void' && <Badge tone="red">Đã hủy</Badge>} {r.has_over_receipt && <Badge tone="amber">Vượt SL đặt</Badge>}</span><span className="num">{fmtNum(r.qty_received)} nhận · {fmtNum(r.qty_rejected)} lỗi</span></li>)}</ul></div>}
          <div><h4 className="mb-1 font-semibold">Lịch sử lệnh</h4>
            <ol className="space-y-1">{o.events?.map((e) => <li key={e.id} className="rounded-lg border border-ink-100 px-3 py-2"><b>{EVENT_LABEL[e.action] ?? e.action}</b> <span className="text-ink-500">· {fmtDateTime(e.at)}</span>
              <div className="text-xs text-ink-500">{describeEvent(e.action, e.data)}</div></li>)}</ol></div>
        </div>
      )}
    </Modal>
  )
}

function describeEvent(action: string, d: Record<string, unknown>): string {
  const st = (v: unknown) => ORDER_STATUS_LABEL[v as OrderStatus] ?? String(v)
  if (action === 'status' || action === 'receipt' || action === 'receipt_void') {
    const parts = [d.from ? `${st(d.from)} → ${st(d.to)}` : '', d.receipt ? `phiếu ${d.receipt}` : '', d.received != null ? `nhận ${d.received}, lỗi ${d.rejected ?? 0}` : '', d.reason ? `lý do: ${d.reason}` : '']
    return parts.filter(Boolean).join(' · ')
  }
  if (action === 'amend') {
    const due = d.due_date as { from: string; to: string } | undefined
    const note = d.note as { from: string; to: string } | undefined
    return [due ? `hạn giao ${fmtDate(due.from)} → ${fmtDate(due.to)}` : '', note ? 'đổi ghi chú' : '', d.reason ? `lý do: ${d.reason}` : ''].filter(Boolean).join(' · ')
  }
  if (action === 'create') return d.source ? `nguồn: ${d.source === 'forecast' ? 'gợi ý dự kiến' : d.source === 'auto' ? 'nhập hàng tự động' : 'nhập tay'}` : ''
  return ''
}

function AmendModal({ order, onClose, onSaved }: { order: ProductionOrder; onClose: () => void; onSaved: (o: ProductionOrder) => void }) {
  const [due, setDue] = useState(order.due_date ?? '')
  const [note, setNote] = useState(order.note)
  const [reason, setReason] = useState('')
  const save = useMutation({
    mutationFn: () => post<ProductionOrder>(`/production/orders/${order.id}/amend`, { due_date: due || null, note, reason, version: order.version }),
    onSuccess: onSaved,
  })
  return (
    <Modal open title={`Điều chỉnh lệnh ${order.number}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Lưu điều chỉnh</Button></>}>
      <div className="space-y-3">
        <Notice tone="info">Lệnh đã phát hành chỉ đổi được hạn giao và ghi chú. Mọi thay đổi được ghi vào lịch sử lệnh. Muốn đổi sản phẩm hoặc số lượng: hủy lệnh rồi tạo lệnh mới.</Notice>
        <label className="field block"><span>Hạn giao</span><input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></label>
        <label className="field block"><span>Ghi chú</span><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <label className="field block"><span>Lý do điều chỉnh</span><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="VD: NCC báo dời lịch" /></label>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}

