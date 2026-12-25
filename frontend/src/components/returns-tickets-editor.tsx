// Phiếu hậu mãi: create / edit modal with the ticket history (rules of the V25 aftercare editor).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { History, RefreshCw } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { get, post, put } from '../lib/api'
import { fmtStamp, fmtVnd } from '../lib/format'
import { useReturnsAccess } from './returns-parts'
import { BASE, CANCELLED, FIELD_LABEL, PAID, STATUSES, STATUS_TONE, errorCode, newRequestKey, parseAmount,
  type Choice, type ConfigList, type HistoryEvent, type Ticket, type TicketSaved } from './returns-tickets-model'
import { Badge, Button, CopyButton, ErrorBox, Field, Modal, Notice, Spinner, toast } from './ui'

const PERSONAL = ['customer_name', 'customer_phone', 'bank_name', 'bank_account', 'account_holder', 'notes'] as const
const who = (name: string) => name.replace(/\s*\(ou_[^)]*\)\s*$/, '')

function useDebounced<T>(value: T, ms = 400): T {
  const [v, setV] = useState(value)
  useEffect(() => { const t = window.setTimeout(() => setV(value), ms); return () => window.clearTimeout(t) }, [value, ms])
  return v
}

const draftOf = (t: Ticket | null) => ({
  order_id: t?.order_id ?? '', customer_name: t?.customer_name ?? '', customer_phone: t?.customer_phone ?? '', product_code: t?.product_code ?? '', product_name: t?.product_name ?? '',
  quantity: String(t?.quantity ?? 1), refund_amount: t?.refund_amount ? new Intl.NumberFormat('vi-VN').format(t.refund_amount) : '', category_id: t?.category_id ?? '', reason_id: t?.reason_id ?? '',
  status: t?.status ?? STATUSES[0], bank_name: t?.bank_name ?? '', bank_account: t?.bank_account ?? '', account_holder: t?.account_holder ?? '', assigned_to_name: t?.assigned_to_name ?? '',
  payment_reference: t?.payment_reference ?? '', notes: t?.notes ?? '',
})
type Draft = ReturnType<typeof draftOf>

/** `choices`: every option of the kind; a retired one is offered only to the ticket that already carries it. */
function optionsFor(all: Choice[], current: string): Choice[] {
  return all.filter((o) => o.active || o.id === current)
}

export function TicketEditor({ ticketId, onClose, onManageConfig }: { ticketId: string | null; onClose: () => void; onManageConfig: () => void }) {
  const detail = useQuery({ queryKey: ['returns', 'tickets', 'one', ticketId], queryFn: () => get<Ticket>(`${BASE}/tickets/${ticketId}`), enabled: !!ticketId, staleTime: 0, gcTime: 0 })
  const history = useQuery({ queryKey: ['returns', 'tickets', 'history', ticketId], queryFn: () => get<{ events: HistoryEvent[] }>(`${BASE}/tickets/${ticketId}/history`), enabled: !!ticketId, staleTime: 0 })
  const { canWrite } = useReturnsAccess()
  const [busy, setBusy] = useState(false)
  const t = detail.data ?? null
  return (
    <Modal open wide title={ticketId ? 'Phiếu hậu mãi' : 'Tạo phiếu hậu mãi'} onClose={onClose}
      subtitle={t ? <span className="inline-flex items-center gap-1"><span className="num font-semibold text-ink-900">{t.ticket_id}</span><CopyButton value={t.ticket_id} label="mã phiếu" /></span> : undefined}
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Đóng</Button>{canWrite && <Button type="submit" form="ticket-form" loading={busy} disabled={!!ticketId && !t}>Lưu phiếu hậu mãi</Button>}</>}>
      {ticketId && detail.isLoading && <Spinner label="Đang lấy phiếu mới nhất…" variant="lines" />}
      {ticketId && detail.error && <ErrorBox error={detail.error} onRetry={() => void detail.refetch()} />}
      {(!ticketId || t) && <Form key={`${t?.id ?? 'new'}-${t?.revision ?? 0}`} ticket={t} onClose={onClose} onManageConfig={onManageConfig} onReload={() => void detail.refetch()} onBusy={setBusy} events={history.data?.events} historyError={history.error} />}
    </Modal>
  )
}

function Form({ ticket, onClose, onManageConfig, onReload, onBusy, events, historyError }:
  { ticket: Ticket | null; onClose: () => void; onManageConfig: () => void; onReload: () => void; onBusy: (b: boolean) => void; events?: HistoryEvent[]; historyError: unknown }) {
  const qc = useQueryClient()
  const { canWrite, canManage } = useReturnsAccess()
  const [draft, setDraft] = useState<Draft>(() => draftOf(ticket))
  const [requestKey] = useState(newRequestKey)
  const [problem, setProblem] = useState('')
  const cfg = useQuery({ queryKey: ['returns', 'tickets', 'config'], queryFn: () => get<ConfigList>(`${BASE}/config`), staleTime: 30_000 })
  const order = useDebounced(draft.order_id.trim())
  const dup = useQuery({ queryKey: ['returns', 'tickets', 'dup', order, ticket?.id], queryFn: () => get<{ items: { id: string; ticket_id: string; status: string }[] }>(`${BASE}/duplicates`, { order_id: order, exclude_id: ticket?.id }), enabled: order.length >= 3 })
  const set = (k: keyof Draft, v: string) => setDraft((d) => ({ ...d, [k]: v }))
  const masked = !!ticket && !canManage                     // an existing ticket: personal values are neither shown nor sent
  const locked = (k: keyof Draft) => !canWrite || (masked && (PERSONAL as readonly string[]).includes(k))
  const choices = (kind: 'category' | 'reason', current: string): Choice[] => optionsFor((cfg.data?.items ?? []).filter((i) => i.kind === kind).map((i) => ({ id: i.id, name: i.name, active: i.active })), current)
    .concat(current && !(cfg.data?.items ?? []).some((i) => i.id === current) ? [{ id: current, name: kind === 'category' ? ticket?.category_name ?? 'Mục cũ' : ticket?.reason_name ?? 'Mục cũ', active: false }] : [])
  const categories = choices('category', draft.category_id)
  const reasons = choices('reason', draft.reason_id)
  const paid = draft.status === PAID

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = { ...draft, quantity: Number(draft.quantity), refund_amount: parseAmount(draft.refund_amount) }
      if (masked) for (const k of PERSONAL) delete body[k]
      return ticket ? put<TicketSaved>(`${BASE}/tickets/${ticket.id}`, { ...body, revision: ticket.revision }) : post<TicketSaved>(`${BASE}/tickets`, { ...body, request_key: requestKey })
    },
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ['returns', 'tickets'] })
      toast.success(r.already_created ? `Phiếu ${r.ticket.ticket_id} đã được tạo từ lần gửi trước. Mở lại để chỉnh sửa nếu cần.` : `Đã lưu phiếu ${r.ticket.ticket_id}.`)
      onClose()
    },
  })
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    setProblem('')
    try { parseAmount(draft.refund_amount) } catch (err) { setProblem((err as Error).message); return }
    save.mutate()
  }
  useEffect(() => { onBusy(save.isPending) }, [save.isPending, onBusy])
  const stale = errorCode(save.error) === 'REVISION_CONFLICT'
  const noOptions = !!cfg.data && (!cfg.data.items.some((i) => i.kind === 'category' && i.active) || !cfg.data.items.some((i) => i.kind === 'reason' && i.active))
  const input = (k: keyof Draft, extra: React.InputHTMLAttributes<HTMLInputElement> = {}) => <input value={draft[k]} onChange={(e) => set(k, e.target.value)} disabled={locked(k) || save.isPending} {...extra} />
  const copyable = (k: keyof Draft, label: string, extra: React.InputHTMLAttributes<HTMLInputElement> = {}): ReactNode => (
    <div className="flex items-center gap-1">{input(k, extra)}{draft[k] && <CopyButton value={draft[k].replace(/\s/g, '')} label={label} />}</div>
  )
  const hiddenHint = masked ? 'Đã ẩn theo quyền của bạn.' : undefined

  return (
    <form id="ticket-form" onSubmit={submit} className="space-y-6">
      {ticket && <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-ink-500">
        <Badge tone={STATUS_TONE[ticket.status] ?? 'gray'}>{ticket.status}</Badge>
        <span>Ngày tạo: {fmtStamp(ticket.created_at)}</span>
        {ticket.created_by_name && <span>Người tạo: {who(ticket.created_by_name)}</span>}
        {ticket.case_number && ticket.case_id && <span>Hồ sơ hoàn: <Link className="font-medium text-brand-700 underline" to={`/returns/cases?case=${ticket.case_id}`}>{ticket.case_number}</Link></span>}
      </div>}
      {!canWrite && <Notice tone="info">Tài khoản của bạn chỉ được xem phiếu hậu mãi.</Notice>}
      {masked && <Notice tone="info">Thông tin khách hàng, ngân hàng và ghi chú bị ẩn theo quyền của bạn. Bạn vẫn cập nhật được trạng thái, số tiền, phân loại và lý do; các thông tin bị ẩn được giữ nguyên.</Notice>}
      {!ticket && !canManage && canWrite && <Notice tone="info">Bạn nhập được thông tin khách và ngân hàng khi tạo phiếu nhưng sẽ không xem lại được sau khi lưu.</Notice>}

      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-ink-900">Thông tin khách &amp; sản phẩm</h3>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Tên / tài khoản khách hàng *" hint={hiddenHint}>{input('customer_name', { required: !masked, maxLength: 200, placeholder: masked ? '••••••' : undefined })}</Field>
          <Field label="Số điện thoại khách">{input('customer_phone', { type: 'tel', maxLength: 40, placeholder: masked ? '••••••' : undefined })}</Field>
          <Field label="Mã đơn hàng">{copyable('order_id', 'mã đơn hàng', { maxLength: 100, autoComplete: 'off', placeholder: 'Điền nếu đã xác định được đơn' })}</Field>
          <Field label="Người phụ trách">{input('assigned_to_name', { maxLength: 200 })}</Field>
          <Field label="Mã sản phẩm / Seller SKU">{input('product_code', { maxLength: 100 })}</Field>
          <Field label="Tên sản phẩm">{input('product_name', { maxLength: 500 })}</Field>
          <Field label="Số lượng *">{input('quantity', { type: 'number', min: 1, max: 10000, step: 1, required: true, inputMode: 'numeric' })}</Field>
          <Field label="Số tiền hoàn (VND) *" error={problem || undefined}>{input('refund_amount', { inputMode: 'numeric', required: true, maxLength: 30, placeholder: 'Ví dụ: 50.000' })}</Field>
        </div>
        {!!dup.data?.items.length && <Notice tone="warning">Đã có {dup.data.items.length} phiếu khác cùng mã đơn: {dup.data.items.slice(0, 3).map((d) => `${d.ticket_id} (${d.status})`).join(', ')}. Kiểm tra các phiếu này khi xử lý yêu cầu.</Notice>}
      </section>

      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-ink-900">Phân loại &amp; lý do</h3>
          <Button type="button" size="sm" variant="secondary" onClick={onManageConfig}>{canManage ? 'Quản lý mục' : 'Xem danh mục'}</Button>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Phân loại *">
            <select value={draft.category_id} onChange={(e) => set('category_id', e.target.value)} required disabled={locked('category_id') || save.isPending}>
              <option value="">Chọn phân loại</option>{categories.map((o) => <option key={o.id} value={o.id}>{o.name}{o.active ? '' : ' · Ngừng dùng'}</option>)}
            </select>
          </Field>
          <Field label="Lý do hoàn tiền *">
            <select value={draft.reason_id} onChange={(e) => set('reason_id', e.target.value)} required disabled={locked('reason_id') || save.isPending}>
              <option value="">Chọn lý do</option>{reasons.map((o) => <option key={o.id} value={o.id}>{o.name}{o.active ? '' : ' · Ngừng dùng'}</option>)}
            </select>
          </Field>
          <Field label="Trạng thái xử lý">
            <select value={draft.status} onChange={(e) => set('status', e.target.value)} disabled={locked('status') || save.isPending}>{STATUSES.map((s) => <option key={s}>{s}</option>)}</select>
          </Field>
        </div>
        {noOptions && <p className="text-xs text-ink-500">Thêm hoặc khôi phục ít nhất một phân loại và lý do để tạo phiếu mới{canManage ? '' : ' (nhờ quản lý thêm)'}.</p>}
      </section>

      <section className="space-y-3">
        <div>
          <h3 className="text-sm font-semibold text-ink-900">Thông tin nhận tiền</h3>
          <p className="text-xs text-ink-500">Có thể bổ sung sau khi tiếp nhận. Cần đầy đủ thông tin ngân hàng khi ghi nhận “Đã hoàn tiền”.</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Ngân hàng">{input('bank_name', { maxLength: 150, required: paid && !masked, placeholder: masked ? '••••••' : 'Tên ngân hàng nhận tiền' })}</Field>
          <Field label="Số tài khoản khách" hint={masked ? undefined : 'Giữ dạng chữ để bảo toàn số 0 đầu.'}>{copyable('bank_account', 'số tài khoản', { maxLength: 100, autoComplete: 'off', autoCorrect: 'off', spellCheck: false, required: paid && !masked, placeholder: masked ? '••••••' : undefined })}</Field>
          <Field label="Tên chủ tài khoản">{input('account_holder', { maxLength: 150, required: paid && !masked, placeholder: masked ? '••••••' : undefined })}</Field>
          <Field label="Mã giao dịch hoàn tiền (nếu có)">{copyable('payment_reference', 'mã giao dịch', { maxLength: 200 })}</Field>
        </div>
      </section>

      <Field label="Ghi chú / nội dung khách yêu cầu">
        <textarea rows={3} value={draft.notes} onChange={(e) => set('notes', e.target.value)} maxLength={5000} disabled={locked('notes') || save.isPending} placeholder={masked ? '••••••' : undefined} />
      </Field>

      {draft.status === CANCELLED && <Notice tone="info">Phiếu đã hủy vẫn được giữ lại để đối chiếu lịch sử và không tính vào số tiền đang xử lý.</Notice>}
      <ErrorBox error={save.error} />
      {stale && <Button type="button" variant="secondary" onClick={onReload}><RefreshCw className="h-4 w-4" />Tải lại phiếu để kiểm tra</Button>}

      {ticket && <TicketHistory events={events} error={historyError} />}
    </form>
  )
}

function TicketHistory({ events, error }: { events?: HistoryEvent[]; error: unknown }) {
  return (
    <section aria-label="Lịch sử phiếu" className="space-y-2 border-t border-ink-100 pt-4">
      <h3 className="flex items-center gap-2 text-sm font-semibold text-ink-900"><History className="h-4 w-4" aria-hidden />Lịch sử phiếu</h3>
      <ErrorBox error={error} />
      {!events && !error && <Spinner variant="lines" />}
      {events && !events.length && <p className="text-sm text-ink-500">Chưa có lịch sử cập nhật.</p>}
      <ol className="space-y-2">
        {events?.map((e) => (
          <li key={e.event_id} className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-ink-100 px-3 py-2 text-sm">
            <div className="min-w-0">
              <b>{e.action === 'created' ? 'Tạo phiếu hậu mãi' : 'Cập nhật phiếu'}</b>
              <div className="text-xs text-ink-500">{fmtStamp(e.performed_at)} · {who(e.performed_by_name) || '—'}</div>
              <div className="mt-0.5 text-[13px]">{e.summary.status || '—'} · {e.summary.refund_amount != null ? fmtVnd(e.summary.refund_amount) : '—'}</div>
              <div className="text-[13px] text-ink-500">{e.summary.category_name || '—'} · {e.summary.reason_name || '—'}</div>
              {e.changed.length > 0 && <div className="mt-1 text-xs text-ink-700">Thay đổi: {e.changed.map((c) => FIELD_LABEL[c] ?? c).join(', ')}</div>}
            </div>
            <Badge tone={e.state === 'completed' ? 'green' : 'amber'}>{e.state === 'completed' ? 'Đã lưu' : 'Lần lưu cần kiểm tra'}</Badge>
          </li>
        ))}
      </ol>
    </section>
  )
}
