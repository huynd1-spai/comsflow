import { useMutation } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { post, put } from '../lib/api'
import { fmtVnd } from '../lib/format'
import {
  BOOKING_LIVE, CONTENT_TYPE_LABEL, PAY_KIND_LABEL, isoToday, strNum, toInt,
  type Booking, type ContentItem, type Payment,
} from './marketing-model'
import { NumField, bookingLabel } from './marketing-ui'
import { Button, ErrorBox, Field, Modal, Notice } from './ui'

const liveBookings = (bs: Booking[], keep?: string) => bs.filter((b) => (BOOKING_LIVE as string[]).includes(b.status) || b.id === keep)

// ---------------------------------------------------------------- content (video / LIVE / follow-up), manual entry
export function ContentFormModal({ item, bookings, defaultBookingId, onClose, onSaved }:
  { item: ContentItem | null; bookings: Booking[]; defaultBookingId?: string; onClose: () => void; onSaved: (c: ContentItem) => void }) {
  const id = useId()
  const [f, setF] = useState({
    booking: item?.booking_id ?? defaultBookingId ?? '', type: item?.type ?? 'video', external_id: item?.external_id ?? '', url: item?.url ?? '', title: item?.title ?? '',
    post_date: item?.post_date ?? '', status: item?.status === 'planned' ? 'planned' : item ? 'posted' : 'posted', views: strNum(item?.views), likes: strNum(item?.likes),
    comments: strNum(item?.comments), shares: strNum(item?.shares), orders: strNum(item?.orders), gmv: strNum(item?.gmv), note: item?.note ?? '',
  })
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const save = useMutation({ meta: { success: 'Đã lưu nội dung.' },
    mutationFn: () => {
      const body = {
        booking_id: f.booking, type: f.type, external_id: f.external_id.trim() || null, url: f.url.trim(), title: f.title.trim(), post_date: f.post_date || null,
        views: toInt(f.views), likes: toInt(f.likes), comments: toInt(f.comments), shares: toInt(f.shares), orders: toInt(f.orders), gmv: toInt(f.gmv),
        status: f.status, note: f.note.trim(), version: item?.version,
      }
      return item ? put<ContentItem>(`/marketing/content/${item.id}`, body) : post<ContentItem>('/marketing/content', body)
    },
    onSuccess: onSaved,
  })
  function submit(e: FormEvent) { e.preventDefault(); save.mutate() }
  return (
    <Modal open wide title={item ? 'Sửa nội dung' : 'Thêm nội dung (nhập tay)'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending} disabled={!f.booking}>Lưu</Button></>)}>
      <form id={id} onSubmit={submit} className="space-y-4">
        <Notice tone="info">Số liệu bạn nhập ở đây là <strong>nhập tay</strong> (từ báo cáo KOC hoặc TikTok Studio). Hoa hồng chỉ tính sau khi bạn bấm <strong>Xác minh</strong>.</Notice>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Booking *">
            <select value={f.booking} onChange={(e) => set('booking', e.target.value)} disabled={!!item} required>
              <option value="">— Chọn booking —</option>
              {liveBookings(bookings, item?.booking_id).map((b) => <option key={b.id} value={b.id}>{bookingLabel(b)}</option>)}
            </select>
          </Field>
          <Field label="Loại">
            <select value={f.type} onChange={(e) => set('type', e.target.value as ContentItem['type'])}>
              {Object.entries(CONTENT_TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="ID video / LIVE" hint="Để trống nếu chưa có. Duy nhất theo loại."><input value={f.external_id} onChange={(e) => set('external_id', e.target.value)} maxLength={100} /></Field>
          <Field label="Trạng thái">
            <select value={f.status} onChange={(e) => set('status', e.target.value)}><option value="planned">Dự kiến</option><option value="posted">Đã đăng</option></select>
          </Field>
          <Field label="URL"><input type="url" value={f.url} onChange={(e) => set('url', e.target.value)} maxLength={500} placeholder="https://www.tiktok.com/…" /></Field>
          <Field label={`Ngày đăng${f.status === 'posted' ? ' *' : ''}`}><input type="date" value={f.post_date} onChange={(e) => set('post_date', e.target.value)} required={f.status === 'posted'} /></Field>
        </div>
        <Field label="Tiêu đề / mô tả"><input value={f.title} onChange={(e) => set('title', e.target.value)} maxLength={300} /></Field>
        <div className="grid gap-3 sm:grid-cols-3">
          <NumField label="Lượt xem" value={f.views} onChange={(v) => set('views', v)} />
          <NumField label="Lượt thích" value={f.likes} onChange={(v) => set('likes', v)} />
          <NumField label="Bình luận" value={f.comments} onChange={(v) => set('comments', v)} />
          <NumField label="Chia sẻ" value={f.shares} onChange={(v) => set('shares', v)} />
          <NumField label="Đơn hàng" value={f.orders} onChange={(v) => set('orders', v)} />
          <NumField label="GMV (₫)" value={f.gmv} onChange={(v) => set('gmv', v)} />
        </div>
        <Field label="Ghi chú / nguồn số liệu"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

// ---------------------------------------------------------------- payments
export function PaymentFormModal({ payment, bookings, defaultBookingId, defaultKind, onClose, onSaved }:
  { payment: Payment | null; bookings: Booking[]; defaultBookingId?: string; defaultKind?: Payment['kind']; onClose: () => void; onSaved: (p: Payment) => void }) {
  const id = useId()
  const [f, setF] = useState({
    booking: payment?.booking_id ?? defaultBookingId ?? '', kind: payment?.kind ?? defaultKind ?? 'fee', amount: strNum(payment?.amount), due_date: payment?.due_date ?? '',
    paidNow: false, paid_date: isoToday(), method: payment?.method ?? '', reference: payment?.reference ?? '', note: payment?.note ?? '',
  })
  const set = (k: keyof typeof f, v: string | boolean) => setF((s) => ({ ...s, [k]: v }))
  const bk = bookings.find((b) => b.id === f.booking)
  const save = useMutation({ meta: { success: 'Đã lưu khoản thanh toán.' },
    mutationFn: () => {
      const body = {
        booking_id: f.booking, amount: toInt(f.amount), kind: f.kind, due_date: f.due_date || null, paid_date: !payment && f.paidNow ? f.paid_date : null,
        method: f.method.trim(), reference: f.reference.trim(), note: f.note.trim(), version: payment?.version,
      }
      return payment ? put<Payment>(`/marketing/payments/${payment.id}`, body) : post<Payment>('/marketing/payments', body)
    },
    onSuccess: onSaved,
  })
  return (
    <Modal open wide title={payment ? 'Sửa khoản thanh toán (đang chờ trả)' : 'Ghi nhận khoản thanh toán'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending} disabled={!f.booking || !toInt(f.amount)}>{f.paidNow && !payment ? 'Ghi nhận đã trả' : 'Lưu khoản chờ trả'}</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Booking *">
            <select value={f.booking} onChange={(e) => set('booking', e.target.value)} disabled={!!payment} required>
              <option value="">— Chọn booking —</option>
              {liveBookings(bookings, payment?.booking_id).map((b) => <option key={b.id} value={b.id}>{bookingLabel(b)}</option>)}
            </select>
          </Field>
          <Field label="Loại khoản">
            <select value={f.kind} onChange={(e) => set('kind', e.target.value)}>{Object.entries(PAY_KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          </Field>
          <NumField label="Số tiền (₫)" value={f.amount} onChange={(v) => set('amount', v)} required />
          <Field label="Hạn trả"><input type="date" value={f.due_date} onChange={(e) => set('due_date', e.target.value)} /></Field>
          <Field label="Hình thức"><input value={f.method} onChange={(e) => set('method', e.target.value)} maxLength={40} placeholder="Chuyển khoản, tiền mặt…" /></Field>
          <Field label="Mã tham chiếu / nội dung CK"><input value={f.reference} onChange={(e) => set('reference', e.target.value)} maxLength={200} /></Field>
        </div>
        {!payment && (
          <div className="rounded-lg border border-ink-100 p-3">
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.paidNow} onChange={(e) => set('paidNow', e.target.checked)} />Đã trả rồi (ghi nhận ngay là Đã trả)</label>
            {f.paidNow && (
              <div className="mt-2 max-w-xs">
                <Field label="Ngày trả *" hint="Khoản đã trả không sửa được; muốn hủy phải ghi nhận khoản hoàn lại."><input type="date" max={isoToday()} value={f.paid_date} onChange={(e) => set('paid_date', e.target.value)} required /></Field>
              </div>
            )}
          </div>
        )}
        {bk && <div className="text-xs text-ink-500">Booking này: phải trả {fmtVnd(bk.money.total_due)}, đã trả {fmtVnd(bk.money.paid)}, còn lại {fmtVnd(bk.money.outstanding)}.</div>}
        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

export function PayModal({ payment, onClose, onSaved }: { payment: Payment; onClose: () => void; onSaved: (p: Payment) => void }) {
  const [paid, setPaid] = useState(isoToday())
  const [method, setMethod] = useState(payment.method)
  const [ref, setRef] = useState(payment.reference)
  const save = useMutation({ meta: { success: 'Đã ghi nhận thanh toán.' },
    mutationFn: () => post<Payment>(`/marketing/payments/${payment.id}/pay`, { paid_date: paid, method: method.trim(), reference: ref.trim(), version: payment.version }),
    onSuccess: onSaved,
  })
  return (
    <Modal open title="Đánh dấu đã trả" onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button loading={save.isPending} disabled={!paid} onClick={() => save.mutate()}>Xác nhận đã trả {fmtVnd(payment.amount)}</Button></>)}>
      <div className="space-y-3">
        <Notice tone="warning">Khoản đã trả <strong>không sửa được</strong>. Nếu nhập nhầm, hãy ghi nhận khoản hoàn lại (refund) để đảo lại; lịch sử vẫn được giữ.</Notice>
        <Field label="Ngày trả *"><input type="date" max={isoToday()} value={paid} onChange={(e) => setPaid(e.target.value)} required autoFocus /></Field>
        <Field label="Hình thức"><input value={method} onChange={(e) => setMethod(e.target.value)} maxLength={40} /></Field>
        <Field label="Mã tham chiếu"><input value={ref} onChange={(e) => setRef(e.target.value)} maxLength={200} /></Field>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
