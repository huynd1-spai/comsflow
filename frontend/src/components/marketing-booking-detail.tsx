import { useMutation, useQuery } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, del, get, post } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { BookingFormModal } from './marketing-forms'
import {
  BOOKING_ACTION, BOOKING_NEXT, type Booking, type BookingDetail, type BookingStatus, type Campaign, type ContentItem, type Payment,
} from './marketing-model'
import { ContentFormModal, PaymentFormModal } from './marketing-money-forms'
import { ContentTable, PaymentTable } from './marketing-tables'
import { ConfirmModal, Flash, StatusTag, Th, useFlash, useInvalidateMk } from './marketing-ui'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Spinner } from './ui'

const COPY: Record<string, string[]> = {
  confirmed: ['Chốt booking: phí cố định trở thành cam kết trong ngân sách chiến dịch (chiến dịch phải đang chạy, cần có số lượng cam kết và hạn giao).'],
  in_progress: ['Booking chuyển sang Đang thực hiện: từ đây chỉ sửa được ghi chú, hạn giao và số lượng cam kết (phí và hoa hồng bị khóa).'],
  delivered: ['Đánh dấu KOC đã giao đủ nội dung cam kết. Hệ thống kiểm tra số video / LIVE / follow-up đã đăng so với cam kết.'],
  settled: ['Tất toán chỉ được khi còn phải trả = 0, không còn khoản chờ trả và không còn nội dung Dự kiến. Sau khi tất toán booking bị khóa hoàn toàn.'],
  draft: ['Đưa về Nháp để chỉnh sửa tự do. Chỉ được khi chưa có nội dung hoặc thanh toán.'],
  cancelled: ['Hủy booking: các khoản chờ trả sẽ chuyển sang Đã hủy; lịch sử nội dung và thanh toán được giữ lại. Chỉ hủy được khi số đã chi net bằng 0 (hãy ghi nhận hoàn lại trước).', 'Booking đã hủy không thể mở lại.'],
}

export function BookingDetailModal({ id, canWrite, campaigns, onClose }: { id: string; canWrite: boolean; campaigns: Campaign[]; onClose: () => void }) {
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const q = useQuery({ queryKey: ['marketing', 'booking', id], queryFn: () => get<BookingDetail>(`/marketing/bookings/${id}`) })
  const [target, setTarget] = useState<BookingStatus | null>(null)
  const [reason, setReason] = useState('')
  const [edit, setEdit] = useState(false)
  const [contentForm, setContentForm] = useState<{ item: ContentItem | null } | null>(null)
  const [payForm, setPayForm] = useState<{ item: Payment | null } | null>(null)
  const [confirmDel, setConfirmDel] = useState(false)

  const change = useMutation({
    mutationFn: (to: BookingStatus) => post<Booking>(`/marketing/bookings/${id}/status`, { status: to, version: q.data!.booking.version, reason: to === 'cancelled' ? reason : '' }),
    onSuccess: (b) => { setTarget(null); setReason(''); flash.ok(`Booking chuyển sang "${b.status_label}".`); invalidate() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) invalidate() },
  })
  const remove = useMutation({ mutationFn: () => del(`/marketing/bookings/${id}`), onSuccess: () => { invalidate(); onClose() } })

  const d = q.data
  const b = d?.booking
  const changed = (msg: string, warnings?: string[]) => { if (warnings?.length) flash.warn(`${msg} ${warnings.join(' ')}`); else if (msg) flash.ok(msg); invalidate() }
  const canEdit = b != null && ['draft', 'confirmed', 'in_progress', 'delivered'].includes(b.status)
  const deletable = b != null && b.status === 'draft' && b.content_count === 0 && b.payments_count === 0 && b.samples === 0

  return (
    <Modal open wide title={b ? `Booking · ${b.koc_name ?? ''} · ${b.campaign_code ?? ''}` : 'Booking'} onClose={onClose}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && b && (
        <div className="space-y-5">
          <Flash items={flash.items} />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <StatusTag kind="booking" value={b.status} />
            {b.past_due && <Badge tone="red">Quá hạn giao</Badge>}
            <span className="text-ink-500">KOC <strong className="text-ink-800">{b.koc_name}</strong>{b.handle ? ` (@${b.handle})` : ''} · Agency: {b.agency_name ?? 'không'} · Booking {fmtDate(b.booked_at)} · Hạn giao {fmtDate(b.due_date)}</span>
          </div>
          {b.status === 'cancelled' && b.cancel_reason && <Notice tone="info">Lý do hủy: {b.cancel_reason}</Notice>}

          <section aria-label="Công nợ booking">
            <Th>Công nợ (tạm tính theo nội dung đã xác minh)</Th>
            <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
              {[['Phí cố định', fmtVnd(b.money.fixed_fee)], [`Hoa hồng ${b.money.commission_percent}%`, `${fmtVnd(b.money.commission_due)}`], ['Thưởng', fmtVnd(b.money.bonus)],
                ['Tổng phải trả', fmtVnd(b.money.total_due)], ['Đã trả', fmtVnd(b.money.paid)], ['Còn lại', fmtVnd(b.money.outstanding)]].map(([k, v], i) => (
                <div key={k} className="rounded-lg border border-ink-100 p-2.5">
                  <div className="text-xs text-ink-500">{k}</div>
                  <div className={`num font-semibold ${i === 5 ? (b.money.outstanding < 0 ? 'text-rose-600' : b.money.outstanding > 0 ? 'text-amber-700' : 'text-emerald-600') : ''}`}>{v}</div>
                  {i === 1 && <div className="text-xs text-ink-500">GMV đã xác minh {fmtVnd(b.money.verified_gmv)}</div>}
                </div>
              ))}
            </div>
            {b.money.overpaid > 0 && <div className="mt-2"><Notice tone="warning">Đã trả vượt phải trả {fmtVnd(b.money.overpaid)}. Kiểm tra lại hoặc ghi nhận hoàn lại.</Notice></div>}
            <p className="mt-2 text-xs text-ink-500">
              Cam kết: {b.deliverables.videos} video, {b.deliverables.lives} LIVE, {b.deliverables.followups} follow-up · Đã đăng: {b.delivered.videos} / {b.delivered.lives} / {b.delivered.followups}.
              Chờ trả: {fmtVnd(b.pending_amount)}{b.overdue_count ? ` (quá hạn ${b.overdue_count} khoản, ${fmtVnd(b.overdue_amount)})` : ''}.
            </p>
          </section>

          {canWrite && (
            <div className="flex flex-wrap gap-2" aria-label="Thao tác booking">
              {BOOKING_NEXT[b.status].map((to) => (
                <Button key={to} variant={to === 'cancelled' ? 'danger' : to === 'draft' ? 'secondary' : 'primary'} size="sm" onClick={() => { change.reset(); setTarget(to) }}>{BOOKING_ACTION[to]}</Button>
              ))}
              {canEdit && <Button size="sm" variant="secondary" onClick={() => setEdit(true)}><Pencil className="h-3.5 w-3.5" />Sửa booking</Button>}
              {deletable && <Button size="sm" variant="ghost" onClick={() => setConfirmDel(true)}><Trash2 className="h-3.5 w-3.5 text-rose-600" />Xóa nháp</Button>}
            </div>
          )}

          <section>
            <div className="mb-2 flex items-center justify-between"><Th>Nội dung (video / LIVE / follow-up)</Th>
              {canWrite && ['confirmed', 'in_progress', 'delivered'].includes(b.status) && <Button size="sm" variant="secondary" onClick={() => setContentForm({ item: null })}><Plus className="h-3.5 w-3.5" />Thêm nội dung</Button>}</div>
            <ContentTable items={d.content.map((c) => ({ ...c, booking_status: b.status }))} canWrite={canWrite} onChanged={changed} onEdit={(c) => setContentForm({ item: c })} />
          </section>

          <section>
            <div className="mb-2 flex items-center justify-between"><Th>Thanh toán</Th>
              {canWrite && ['confirmed', 'in_progress', 'delivered'].includes(b.status) && <Button size="sm" variant="secondary" onClick={() => setPayForm({ item: null })}><Plus className="h-3.5 w-3.5" />Thêm khoản</Button>}</div>
            <PaymentTable items={d.payments.map((p) => ({ ...p, booking_status: b.status }))} canWrite={canWrite} onChanged={changed} onEdit={(p) => setPayForm({ item: p })} />
          </section>

          <section>
            <Th>Đơn hàng mẫu</Th>
            {d.samples.length === 0 ? <p className="text-sm text-ink-500">Chưa gửi mẫu. <Link to="/marketing/samples" className="font-medium text-brand-700 underline">Tạo / gắn đơn mẫu</Link>.</p> : (
              <ul className="space-y-1 text-sm">{d.samples.map((s) => <li key={s.id}>{s.order?.number} · {s.order?.status_label} · {fmtNum(s.order?.qty ?? 0)} sp · giá vốn {s.order?.missing_cost ? 'còn thiếu' : fmtVnd(s.order?.cogs)}</li>)}</ul>
            )}
          </section>
        </div>
      )}

      {target && b && (
        <ConfirmModal title={BOOKING_ACTION[target]} confirmLabel={BOOKING_ACTION[target]} variant={target === 'cancelled' ? 'danger' : 'primary'} loading={change.isPending} error={change.error}
          onClose={() => { setTarget(null); change.reset() }} onConfirm={() => change.mutate(target)}>
          {COPY[target].map((t) => <p key={t} className="mb-1">{t}</p>)}
          {target === 'cancelled' && <Field label="Lý do hủy"><input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} /></Field>}
        </ConfirmModal>
      )}
      {confirmDel && <ConfirmModal title="Xóa booking nháp" confirmLabel="Xóa" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => setConfirmDel(false)} onConfirm={() => remove.mutate()}>Booking Nháp chưa có nội dung, thanh toán hay đơn mẫu sẽ bị xóa hẳn. Các booking khác không bị ảnh hưởng.</ConfirmModal>}
      {edit && b && <BookingFormModal booking={b} campaigns={campaigns} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); flash.ok('Đã lưu booking.'); invalidate() }} />}
      {contentForm && b && <ContentFormModal item={contentForm.item} bookings={[b]} defaultBookingId={b.id} onClose={() => setContentForm(null)} onSaved={() => { setContentForm(null); changed('Đã lưu nội dung.') }} />}
      {payForm && b && <PaymentFormModal payment={payForm.item} bookings={[b]} defaultBookingId={b.id} onClose={() => setPayForm(null)} onSaved={(p) => { setPayForm(null); changed('Đã lưu khoản thanh toán.', p.warnings) }} />}
    </Modal>
  )
}
