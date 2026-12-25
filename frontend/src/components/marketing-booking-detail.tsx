import { useMutation, useQuery } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, del, get, post } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { BookingFormModal } from './marketing-forms'
import {
  BOOKING_LABEL, BOOKING_STATUS_LIST, type Booking, type BookingDetail, type BookingStatus, type Campaign, type ContentItem, type Payment,
} from './marketing-model'
import { SOURCE_LABEL } from './marketing-ref-model'
import { ContentFormModal, PaymentFormModal } from './marketing-money-forms'
import { ContentTable, PaymentTable } from './marketing-tables'
import { ConfirmModal, Flash, StatusTag, Th, campaignText, useFlash, useInvalidateMk } from './marketing-ui'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Spinner } from './ui'

const COPY: Partial<Record<BookingStatus, string>> = {
  settled: 'Tất toán (tùy chọn) chỉ được khi còn phải trả = 0, không còn khoản chờ trả và không còn số liệu video Dự kiến.',
  cancelled: 'Booking đã hủy bị loại khỏi mọi báo cáo chi phí. Các khoản đang chờ trả chuyển sang Đã hủy; lịch sử thanh toán được giữ.',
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
    onSuccess: (b) => { setTarget(null); setReason(''); const msg = `Booking chuyển sang "${b.status_label}".`; if (b.warnings?.length) flash.warn(`${msg} ${b.warnings.join(' ')}`); else flash.ok(msg); invalidate() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) invalidate() },
  })
  const remove = useMutation({ meta: { success: 'Đã xóa booking.' }, mutationFn: () => del(`/marketing/bookings/${id}`), onSuccess: () => { invalidate(); onClose() } })

  const d = q.data
  const b = d?.booking
  const changed = (msg: string, warnings?: string[]) => { if (warnings?.length) flash.warn(`${msg} ${warnings.join(' ')}`); else if (msg) flash.ok(msg); invalidate() }
  const deletable = b != null && b.status === 'draft' && b.content_count === 0 && b.payments_count === 0 && b.samples === 0

  return (
    <Modal open wide title={b ? `Booking · ${b.koc_name ?? ''} · ${campaignText(b)}` : 'Booking'} onClose={onClose}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && b && (
        <div className="space-y-5">
          <Flash items={flash.items} />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <StatusTag kind="booking" value={b.status} />
            {b.past_due && <Badge tone="red">Quá hạn giao</Badge>}
            <span className="text-ink-500">KOC <strong className="text-ink-800">{b.koc_name}</strong>{b.handle ? ` (@${b.handle})` : ''} · {SOURCE_LABEL[b.booking_type]}{b.agency_name ? ` (${b.agency_name})` : ''} · Phụ trách: {b.owner_name || 'chưa phân công'} · {fmtDate(b.start_date)} – {fmtDate(b.end_date)}{b.attribution_approved ? ' · attribution đã duyệt' : ''}</span>
          </div>
          {b.status === 'cancelled' && b.cancel_reason && <Notice tone="info">Lý do hủy: {b.cancel_reason}</Notice>}

          <section aria-label="Chi phí ghi nhận">
            <Th>Chi phí ghi nhận (không phụ thuộc đã trả hay chưa)</Th>
            <div className="grid gap-2 sm:grid-cols-4">
              {[['Booking fee', b.fixed_fee], ['Phí Agency', b.agency_fee], ['Chi phí đơn mẫu', b.sample_cost], ['Tổng ghi nhận', b.recorded_cost]].map(([k, v]) => (
                <div key={k} className="rounded-lg border border-ink-100 p-2.5"><div className="text-xs text-ink-500">{k}</div><div className="num font-semibold">{fmtVnd(v as number)}</div></div>
              ))}
            </div>
            {b.status === 'cancelled' && <p className="mt-1 text-xs text-ink-500">Booking đã hủy: không tính vào chi phí.</p>}
          </section>

          <section aria-label="Công nợ booking">
            <Th>Công nợ KOC (tùy chọn thanh toán)</Th>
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
            <div className="flex flex-wrap items-end gap-2" aria-label="Thao tác booking">
              <label className="field block"><span>Đổi trạng thái</span>
                <select value={b.status} onChange={(e) => { const to = e.target.value as BookingStatus; change.reset(); if (COPY[to]) setTarget(to); else change.mutate(to) }} disabled={change.isPending}>
                  {BOOKING_STATUS_LIST.map((s) => <option key={s} value={s}>{BOOKING_LABEL[s]}{s === 'settled' ? ' (tùy chọn)' : ''}</option>)}
                </select>
              </label>
              <Button size="sm" variant="secondary" onClick={() => setEdit(true)}><Pencil className="h-3.5 w-3.5" />Sửa booking</Button>
              {deletable && <Button size="sm" variant="ghost" onClick={() => setConfirmDel(true)}><Trash2 className="h-3.5 w-3.5 text-rose-600" />Xóa</Button>}
              {!target && <ErrorBox error={change.error} />}
            </div>
          )}

          <section>
            <div className="mb-2 flex items-center justify-between"><Th>Số liệu theo video (tùy chọn)</Th>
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
            {d.samples.length === 0 ? <p className="text-sm text-ink-500">Chưa gửi mẫu. <Link to="/marketing/samples" className="font-medium text-brand-700 underline">Tạo đơn mẫu</Link>.</p> : (
              <ul className="space-y-1 text-sm">{d.samples.map((s) => <li key={s.id}>{s.code} · {s.status} · {fmtNum(s.units)} sp · tổng chi phí {fmtVnd(s.total_cost)}{s.missing_cost ? ' (còn thiếu giá vốn)' : ''}{s.order ? ` · đơn nội bộ ${s.order.number}` : ''}</li>)}</ul>
            )}
          </section>
        </div>
      )}

      {target && b && (
        <ConfirmModal title={BOOKING_LABEL[target]} confirmLabel={`Chuyển sang ${BOOKING_LABEL[target]}`} variant={target === 'cancelled' ? 'danger' : 'primary'} loading={change.isPending} error={change.error}
          onClose={() => { setTarget(null); change.reset() }} onConfirm={() => change.mutate(target)}>
          <p className="mb-1">{COPY[target]}</p>
          {target === 'cancelled' && <Field label="Lý do hủy"><input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} /></Field>}
        </ConfirmModal>
      )}
      {confirmDel && <ConfirmModal title="Xóa booking" confirmLabel="Xóa" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => setConfirmDel(false)} onConfirm={() => remove.mutate()}>Booking Chờ xác nhận chưa có nội dung, công việc, thanh toán hay đơn mẫu sẽ bị xóa hẳn. Các booking khác không bị ảnh hưởng.</ConfirmModal>}
      {edit && b && <BookingFormModal booking={b} campaigns={campaigns} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); flash.ok('Đã lưu booking.'); invalidate() }} />}
      {contentForm && b && <ContentFormModal item={contentForm.item} bookings={[b]} defaultBookingId={b.id} onClose={() => setContentForm(null)} onSaved={() => { setContentForm(null); changed('Đã lưu nội dung.') }} />}
      {payForm && b && <PaymentFormModal payment={payForm.item} bookings={[b]} defaultBookingId={b.id} onClose={() => setPayForm(null)} onSaved={(p) => { setPayForm(null); changed('Đã lưu khoản thanh toán.', p.warnings) }} />}
    </Modal>
  )
}
