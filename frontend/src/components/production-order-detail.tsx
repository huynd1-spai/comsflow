// One production order: lines, receiving, cancel / delete actions, delivery history, photos and the edit log.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, PackagePlus, Pencil, Printer, RotateCcw, Trash2, Undo2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, get, post, session } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { Attachments, ImageViewer } from './production-images'
import { ClosingSection, ScheduleSection, StandardsSection } from './production-order-quality'
import { REVISION_LABEL, fmtDateTime, newId, type Order, type OrderStateSnapshot, type Receipt, type Revision } from './production-model'
import { DeliveryBadge, ExportButtons, PriorityBadge, ProductThumb, Progress, today, usePermissions } from './production-parts'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, toastResult, Drawer } from './ui'

export type OrderActionName = 'cancel' | 'reopen' | 'delete' | 'restore'
const ACTION_TEXT: Record<OrderActionName, { title: string; body: string }> = {
  cancel: { title: 'Hủy phần còn chờ', body: 'Chỉ hủy phần chưa nhận; số đã nhận và biên nhận được giữ nguyên.' },
  reopen: { title: 'Khôi phục phần chưa nhận', body: 'Phần chưa nhận được tính lại là hàng xưởng còn nợ.' },
  delete: { title: 'Chuyển lệnh vào "Lệnh đã xóa"', body: 'Xóa mềm giữ toàn bộ dòng hàng, biên nhận và nhật ký. Có thể khôi phục.' },
  restore: { title: 'Khôi phục lệnh', body: 'Lệnh quay lại danh sách vận hành, giữ nguyên số liệu.' },
}

export function OrderActionModal({ order, action, onClose, onDone }: { order: Order; action: OrderActionName; onClose: () => void; onDone: (o: Order) => void }) {
  const qc = useQueryClient()
  const [reason, setReason] = useState('')
  const run = useMutation({
    mutationFn: () => post<Order>(`/production/orders/${order.id}/${action}`, { version: order.version, reason: reason.trim() }),
    onSuccess: (o) => { void qc.invalidateQueries({ queryKey: ['production'] }); onDone(o) },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  return (
    <Modal open title={`${ACTION_TEXT[action].title} — ${order.code}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Quay lại</Button><Button variant={action === 'delete' || action === 'cancel' ? 'danger' : 'primary'} disabled={reason.trim().length < 3} loading={run.isPending} onClick={() => run.mutate()}>Xác nhận thao tác</Button></>}>
      <div className="space-y-3">
        <Notice tone="warning">{ACTION_TEXT[action].body}</Notice>
        <Field label="Lý do thao tác (bắt buộc, ít nhất 3 ký tự)"><textarea rows={2} maxLength={450} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <ErrorBox error={run.error} />
      </div>
    </Modal>
  )
}

const esc = (v: unknown) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/** Plain printable factory document (the browser's "Save as PDF" makes the PDF). */
function printOrder(o: Order) {
  const w = window.open('', '_blank', 'width=900,height=700')
  if (!w) return
  const rows = o.lines.map((l) => `<tr>${[l.sku, l.color, l.size, l.goods_type ?? '', l.priority, l.qty, l.received, o.cancelled ? 0 : Math.max(0, l.qty - l.received)].map((c) => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')
  w.document.write(`<!doctype html><meta charset="utf-8"><title>${esc(o.code)}</title>
<style>body{font:13px sans-serif;margin:24px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #999;padding:4px 6px;text-align:left}</style>
<h2>LỆNH SẢN XUẤT · ${esc(o.code)}</h2><p><b>${esc(o.supplier)}</b> · Người đặt: ${esc(o.requested_by)} · Lập: ${esc(fmtDate(o.date))} · Hẹn giao: ${esc(o.delivery ? fmtDate(o.delivery) : 'Chưa hẹn')}</p>
<p>${esc(o.notes)}</p><table><tr>${['Mã SP', 'Màu', 'Size', 'Loại hàng', 'Ưu tiên', 'SL đặt', 'Đã nhận', 'Còn chờ'].map((h) => `<th>${h}</th>`).join('')}</tr>${rows}</table>
<p>Tổng đặt ${o.totals.placed} · Đã nhận ${o.totals.received} · Còn chờ ${o.totals.pending} · Giao dư ${o.totals.excess}</p>`)
  w.document.close()
  w.focus()
  w.print()
}

export function OrderDetailModal({ id, onClose, onEdit }: { id: string; onClose: () => void; onEdit?: (o: Order) => void }) {
  const perms = usePermissions()
  const q = useQuery({ queryKey: ['production', 'order', id], queryFn: () => get<Order>(`/production/orders/${id}`) })
  const o = q.data
  const [action, setAction] = useState<OrderActionName | null>(null)
  const archived = !!o?.deleted_at
  if (o && action) return <OrderActionModal order={o} action={action} onClose={() => setAction(null)} onDone={() => setAction(null)} />
  return (
    <Drawer open wide title={o ? `${archived ? 'Lệnh đã xóa · ' : ''}${o.code}` : 'Lệnh sản xuất'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {o && (
        <div className="space-y-5 text-sm">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1">
              <div className="text-base font-bold">{o.supplier}</div>
              <div className="text-ink-500">Người đặt: {o.requested_by} · Lập: {fmtDateTime(o.ordered_at)}</div>
              <div className="flex flex-wrap items-center gap-2">Hẹn giao: <b>{o.delivery ? fmtDate(o.delivery) : 'Chưa hẹn'}</b>{o.overdue && <Badge tone="red">Quá hạn</Badge>}<Badge tone="brand">{o.stage}</Badge><DeliveryBadge status={o.totals.delivery_status} cancelled={o.cancelled} /><Badge>Nội bộ: {o.status}</Badge>{o.legacy && <Badge>Dữ liệu cũ</Badge>}</div>
              {o.notes && <p className="rounded-lg bg-ink-50 p-2">{o.notes}</p>}
              {archived && <Notice tone="warning">Đã xóa bởi {o.deleted_by} — {o.deleted_reason}</Notice>}
            </div>
            <div className="text-right"><div className="text-[11px] text-ink-500">Giao vật lý: nhận mới / đặt</div><div className="num text-lg font-bold">{fmtNum(o.totals.received)} / {fmtNum(o.totals.placed)}</div><Progress percent={o.totals.percent} />
              <div className="mt-1 text-[11px] text-ink-500">Đáp ứng chất lượng: đạt QC</div><div className="num font-bold">{o.quality.assessed ? `${fmtNum(o.quality.accepted)} / ${fmtNum(o.totals.placed)}` : 'Chưa kiểm'}</div></div>
          </div>
          <StandardsSection key={`std-${o.id}`} order={o} />
          <div className="flex flex-wrap gap-2">
            <ExportButtons kind={archived ? 'archived' : 'orders'} query={{ order_id: o.id }} label="Lệnh" />
            <Button size="sm" variant="secondary" onClick={() => printOrder(o)}><Printer className="h-4 w-4" />In / PDF</Button>
            {!archived && !o.closure && perms.order && onEdit && <Button size="sm" variant="secondary" onClick={() => onEdit(o)}><Pencil className="h-4 w-4" />Chỉnh sửa</Button>}
            {!archived && !o.closure && (o.confirmation ? perms.archive : perms.order) && !o.cancelled && o.totals.pending > 0 && <Button size="sm" variant="secondary" onClick={() => setAction('cancel')}><Ban className="h-4 w-4" />Hủy phần còn chờ</Button>}
            {!archived && !o.closure && (o.confirmation ? perms.archive : perms.order) && o.cancelled && <Button size="sm" variant="secondary" onClick={() => setAction('reopen')}><Undo2 className="h-4 w-4" />Khôi phục phần chờ</Button>}
            {!archived && !o.closure && perms.archive && <Button size="sm" variant="ghost" onClick={() => setAction('delete')}><Trash2 className="h-4 w-4 text-rose-600" />Xóa mềm</Button>}
            {archived && perms.archive && <Button size="sm" onClick={() => setAction('restore')}><RotateCcw className="h-4 w-4" />Khôi phục</Button>}
          </div>
          <ReceiveTable key={o.id} order={o} canReceive={perms.receive && !archived && !o.cancelled && !o.closure} />
          <ScheduleSection key={`sched-${o.id}`} order={o} />
          <ClosingSection key={`close-${o.id}`} order={o} />
          <Receipts order={o} canVoid={perms.admin && !archived} />
          {!!o.images?.length && <ImageList images={o.images} />}
          <Revisions revisions={o.revisions ?? []} />
        </div>
      )}
    </Drawer>
  )
}

const badQty = (v: string | undefined) => !!v && v.trim() !== '' && (!/^\d+$/.test(v.trim()) || Number(v) > 1_000_000)

function ReceiveTable({ order, canReceive }: { order: Order; canReceive: boolean }) {
  const qc = useQueryClient()
  const [qty, setQty] = useState<Record<number, string>>({})
  const [day, setDay] = useState(today())
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const setDone = toastResult
  // one key per distinct payload: a retry of the same delivery can never be booked twice
  const retry = useRef<{ payload: string; key: string } | null>(null)
  const send = useMutation({
    mutationFn: (body: { version: number; date: string; note: string; lines: { line_id: number; qty: number }[] }) => {
      const payload = JSON.stringify(body)
      if (retry.current?.payload !== payload) retry.current = { payload, key: newId() }
      return postWithKey(`/production/orders/${order.id}/receipts`, body, retry.current.key)
    },
    onSuccess: (r) => { retry.current = null; setQty({}); setNote(''); setDone(`Đã ghi nhận phiếu ${r.number}: ${fmtNum(r.received)} sản phẩm. Tồn kho không thay đổi.`); void qc.invalidateQueries({ queryKey: ['production'] }) },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  function submit() {
    setDone('')
    const entries = Object.entries(qty).filter(([, v]) => v.trim() !== '' && v.trim() !== '0')
    if (!day || !entries.length) return setError('Chọn ngày nhận và nhập số lượng cho ít nhất một SKU.')
    if (entries.some(([, v]) => !/^\d+$/.test(v.trim()) || Number(v) > 1_000_000)) return setError('Số nhận phải là số nguyên từ 1 đến 1.000.000.')
    if (day > today()) return setError('Ngày nhận hàng không được ở tương lai.')
    setError('')
    send.mutate({ version: order.version, date: day, note, lines: entries.map(([k, v]) => ({ line_id: Number(k), qty: Number(v) })) })
  }
  return (
    <form onSubmit={(e) => { e.preventDefault(); submit() }} className="space-y-3" noValidate>
      <Table head={[{ label: 'Ảnh' }, { label: 'Mã · màu' }, { label: 'Size' }, { label: 'Ưu tiên' }, { label: 'Đặt', right: true }, { label: 'Đã nhận', right: true }, { label: 'Còn chờ', right: true }, { label: 'Giao dư', right: true }, ...(canReceive ? [{ label: 'Nhận đợt này', right: true }] : [])]}>
        {order.lines.map((l) => (
          <tr key={l.id}>
            <Td><ProductThumb url={l.photo_url} source={l.photo_source} label={`${l.sku} ${l.color}`} /></Td>
            <Td><b>{l.sku}</b><div className="text-xs text-ink-500">{l.color}{l.goods_type && ` · ${l.goods_type}`}</div></Td>
            <Td>{l.size}</Td><Td><PriorityBadge value={l.priority} /></Td>
            <Td right>{fmtNum(l.qty)}</Td><Td right>{fmtNum(l.received)}</Td>
            <Td right>{fmtNum(order.cancelled ? 0 : Math.max(0, l.qty - l.received))}</Td>
            <Td right className={l.received > l.qty ? 'font-semibold text-sky-700' : ''}>{fmtNum(Math.max(0, l.received - l.qty))}</Td>
            {canReceive && <Td right><input inputMode="numeric" className="num !w-24 text-right" aria-invalid={error && badQty(qty[l.id]) ? true : undefined} aria-describedby={error ? `receive-error-${order.id}` : undefined} aria-label={`Nhận ${l.sku} ${l.color} ${l.size}`} value={qty[l.id] ?? ''} onChange={(e) => setQty({ ...qty, [l.id]: e.target.value })} /></Td>}
          </tr>
        ))}
      </Table>
      <p className="text-ink-500">Đã đặt {fmtNum(order.totals.placed)} · Nhận mới {fmtNum(order.totals.received)} · Chờ giao mới {fmtNum(order.totals.pending)} · Giao dư {fmtNum(order.totals.excess)}. Được nhận vượt số đặt; thiếu/dư tính riêng từng SKU.</p>
      <p className="text-ink-500">QC: {order.quality.assessed ? `đạt ${fmtNum(order.quality.accepted)}` : 'chưa kiểm'} · chờ kiểm {fmtNum(order.quality.pending_qc)}{order.quality.blocked > 0 && ` (treo ${fmtNum(order.quality.blocked)})`} · chờ sửa {fmtNum(order.quality.rework_open)} · loại {fmtNum(order.quality.rejected)} · còn thiếu đạt QC {fmtNum(order.quality.quality_short)}{order.quality.legacy_unassessed > 0 && ` · hàng cũ chưa đánh giá ${fmtNum(order.quality.legacy_unassessed)}`}. <Link className="underline" to="/production/qc">Mở QC hàng về</Link></p>
      {canReceive && (
        <div className="grid gap-3 sm:grid-cols-[11rem_1fr_auto] sm:items-end">
          <Field label="Ngày nhận hàng" error={/ngày nhận/i.test(error) ? error : undefined}><input type="date" value={day} max={today()} onChange={(e) => setDay(e.target.value)} /></Field>
          <Field label="Ghi chú đợt giao"><input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} placeholder="VD: giao đợt 1, thiếu size M" /></Field>
          <Button type="submit" loading={send.isPending}><PackagePlus className="h-4 w-4" />Ghi nhận hàng giao</Button>
        </div>
      )}
      {error && !/tương lai/.test(error) && <div id={`receive-error-${order.id}`} role="alert" className="text-[13px] font-medium text-danger">{error}</div>}
      <ErrorBox error={send.error} />
    </form>
  )
}

/** POST with an Idempotency-Key header (the shared API helper has no header option). */
async function postWithKey(path: string, body: unknown, key: string): Promise<{ number: string; received: number }> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', 'Idempotency-Key': key }
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  const res = await fetch(`/api${path}`, { method: 'POST', headers, body: JSON.stringify(body) })
    .catch(() => { throw new ApiError(0, 'Không kết nối được máy chủ. Kiểm tra mạng rồi bấm lại; số đã nhập vẫn được giữ và phiếu không bị ghi hai lần.', null) })
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const detail = data?.detail
    throw new ApiError(res.status, typeof detail === 'string' ? detail : detail?.message ?? `Lỗi ${res.status}`, detail)
  }
  return data
}

function Receipts({ order, canVoid }: { order: Order; canVoid: boolean }) {
  const qc = useQueryClient()
  const [voiding, setVoiding] = useState<Receipt | null>(null)
  const [reason, setReason] = useState('')
  const [photos, setPhotos] = useState<string | null>(null)
  const run = useMutation({ meta: { success: 'Đã hủy phiếu nhận hàng.' },
    mutationFn: (r: Receipt) => api('POST', `/production/receipts/${r.id}/void`, { body: { reason: reason.trim() } }),
    onSuccess: () => { setVoiding(null); setReason(''); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  const receipts = order.receipts ?? []
  return (
    <section>
      <h4 className="mb-1 font-semibold">Lịch sử các đợt giao</h4>
      {receipts.length === 0 ? <p className="text-ink-500">Chưa ghi nhận đợt giao nào.</p> : (
        <ul className="space-y-2">
          {receipts.map((r) => (
            <li key={r.id} className="rounded-lg border border-ink-100 p-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span><b>{r.number}</b> · {fmtDate(r.date)} · {r.actor} · {fmtNum(r.total)} sp {r.draft_id && <Badge tone="blue">Từ phiếu hàng về</Badge>} {r.kind === 'replacement' && <Badge tone="brand">Giao bù hàng lỗi</Badge>} {r.backdated && <Badge tone="amber">Ghi lùi ngày</Badge>} {r.legacy && <Badge>Hàng cũ · chưa đánh giá QC</Badge>} {r.void && <Badge tone="red">Đã đảo</Badge>}</span>
                <span className="flex gap-1">
                  <Button size="sm" variant="ghost" aria-expanded={photos === r.id} onClick={() => setPhotos(photos === r.id ? null : r.id)}>Ảnh phiếu kiểm</Button>
                  {canVoid && !r.void && <Button size="sm" variant="ghost" onClick={() => { run.reset(); setVoiding(r) }}>Đảo phiếu (quản trị)</Button>}
                </span>
              </div>
              <div className={`text-xs ${r.void ? 'text-ink-500 line-through' : 'text-ink-500'}`}>{r.lines.map((l) => `${l.sku} ${l.color} ${l.size} ×${l.qty}`).join(' · ')}{r.note && ` — ${r.note}`}</div>
              {r.void && <div className="text-xs text-rose-700">Đảo bởi {r.void.by}: {r.void.reason}</div>}
              {voiding?.id === r.id && (
                <div className="mt-2 space-y-2 rounded-lg bg-rose-50 p-2">
                  <p>Đảo phiếu trừ lại số đã nhận của lệnh. Phiếu gốc được giữ nguyên kèm bản ghi đảo.</p>
                  <Field label="Lý do đảo phiếu"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
                  <div className="flex gap-2"><Button size="sm" variant="secondary" onClick={() => setVoiding(null)}>Không đảo</Button><Button size="sm" variant="danger" disabled={reason.trim().length < 3} loading={run.isPending} onClick={() => run.mutate(r)}>Đảo phiếu</Button></div>
                  <ErrorBox error={run.error} />
                </div>
              )}
              {photos === r.id && <div className="mt-2"><Attachments kind="receipt" targetId={r.draft_id ?? r.id} defaultDate={r.date} /></div>}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function ImageList({ images }: { images: { id: string; name: string }[] }) {
  const [open, setOpen] = useState<{ id: string; name: string } | null>(null)
  return (
    <section>
      <h4 className="mb-1 font-semibold">Phiếu kiểm kho đính kèm</h4>
      <div className="flex flex-wrap gap-2">{images.map((i) => <Button key={i.id} size="sm" variant="secondary" onClick={() => setOpen(i)}>{i.name}</Button>)}</div>
      {open && <ImageViewer id={open.id} name={open.name} onClose={() => setOpen(null)} />}
    </section>
  )
}

/** Human-readable differences between the saved before and after states. */
function changes(before: OrderStateSnapshot | null, after: OrderStateSnapshot | null): string[] {
  if (!before || !after || !after.lines) return []
  const out: string[] = []
  const fields: [keyof OrderStateSnapshot, string][] = [['code', 'Mã lệnh'], ['supplier', 'Xưởng'], ['delivery', 'Hẹn giao'], ['status', 'Trạng thái'], ['requested_by', 'Người đặt'], ['notes', 'Ghi chú'], ['cancelled', 'Hủy phần chờ'], ['ordered_at', 'Ngày lập']]
  for (const [k, label] of fields) if (before[k] !== after[k]) out.push(`${label}: ${String(before[k] ?? '—')} → ${String(after[k] ?? '—')}`)
  const key = (l: { sku: string; color: string; size: string }) => `${l.sku} ${l.color} ${l.size}`
  const old = new Map(before.lines.map((l) => [key(l), l]))
  for (const l of after.lines) {
    const p = old.get(key(l))
    if (!p) out.push(`Thêm ${key(l)}: ${l.qty}`)
    else {
      if (p.qty !== l.qty) out.push(`${key(l)}: số đặt ${p.qty} → ${l.qty}`)
      if (p.priority !== l.priority) out.push(`${key(l)}: ưu tiên ${p.priority} → ${l.priority}`)
      if (p.goods_type !== l.goods_type) out.push(`${key(l)}: loại hàng ${p.goods_type ?? '—'} → ${l.goods_type ?? '—'}`)
      old.delete(key(l))
    }
  }
  for (const [k, p] of old) out.push(`Bỏ ${k} (đặt ${p.qty})`)
  return out
}

function Revisions({ revisions }: { revisions: Revision[] }) {
  return (
    <section>
      <h4 className="mb-1 font-semibold">Nhật ký lệnh</h4>
      <ol className="space-y-1">
        {revisions.map((r) => (
          <li key={r.id} className="rounded-lg border border-ink-100 px-3 py-2">
            <b>{REVISION_LABEL[r.action] ?? r.action}</b> <span className="text-ink-500">· {fmtDateTime(r.at)} · {r.actor}{r.reason && ` · ${r.reason}`}</span>
            {r.after?.receipt && <span className="text-ink-500"> · {r.after.receipt}</span>}
            {changes(r.before, r.after).map((c) => <div key={c} className="text-xs text-ink-500">{c}</div>)}
          </li>
        ))}
      </ol>
    </section>
  )
}
