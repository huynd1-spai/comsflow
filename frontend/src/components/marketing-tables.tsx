import { useMutation } from '@tanstack/react-query'
import { Ban, CheckCircle2, Pencil, RotateCcw, Trash2, Undo2, Wallet } from 'lucide-react'
import { useState } from 'react'
import { ApiError, del, post } from '../lib/api'
import { fmtDate, fmtNum, fmtPct, fmtVnd } from '../lib/format'
import { BOOKING_LIVE, type ContentItem, type Payment } from './marketing-model'
import { PayModal } from './marketing-money-forms'
import { ConfirmModal, StatusTag } from './marketing-ui'
import { Badge, Button, Empty, Table, Td, ActionMenu } from './ui'

const live = (s?: string) => !s || (BOOKING_LIVE as string[]).includes(s)

// ---------------------------------------------------------------- content
export function ContentTable({ items, canWrite, showBooking, onChanged, onEdit }:
  { items: ContentItem[]; canWrite: boolean; showBooking?: boolean; onChanged: (msg: string) => void; onEdit: (c: ContentItem) => void }) {
  const [verifyTarget, setVerify] = useState<{ item: ContentItem; to: 'verified' | 'posted' } | null>(null)
  const [delTarget, setDel] = useState<ContentItem | null>(null)
  const status = useMutation({ meta: { success: 'Đã đổi trạng thái nội dung.' },
    mutationFn: ({ item, to }: { item: ContentItem; to: string }) => post<ContentItem>(`/marketing/content/${item.id}/status`, { status: to, version: item.version }),
    onSuccess: (_r, v) => { setVerify(null); onChanged(v.to === 'verified' ? 'Đã xác minh nội dung: hoa hồng được tính trên GMV này.' : 'Đã bỏ xác minh: hoa hồng của nội dung này không còn được tính.') },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) onChanged('') },
  })
  const remove = useMutation({ meta: { success: 'Đã xóa nội dung.' },
    mutationFn: (c: ContentItem) => del(`/marketing/content/${c.id}`),
    onSuccess: () => { setDel(null); onChanged('Đã xóa nội dung.') },
  })
  if (!items.length) return <Empty>Chưa có nội dung nào.</Empty>
  const head = [
    ...(showBooking ? [{ label: 'KOC / chiến dịch' }] : []), { label: 'Loại' }, { label: 'ID / tiêu đề' }, { label: 'Ngày đăng' }, { label: 'Lượt xem', right: true },
    { label: 'Tương tác', right: true }, { label: 'Đơn', right: true }, { label: 'GMV', right: true }, { label: 'Nguồn' }, { label: 'Trạng thái' }, { label: 'Thao tác', right: true },
  ]
  return (
    <>
      <Table paginate unit="nội dung" pageParam="p34" head={head}>
        {items.map((c) => (
          <tr key={c.id}>
            {showBooking && <Td><div className="font-medium">{c.koc_name}</div><div className="text-xs text-ink-500">{c.campaign_code}{c.handle ? ` · @${c.handle}` : ''}</div></Td>}
            <Td>{c.type_label}</Td>
            <Td>
              <div className="max-w-[16rem] truncate">{c.url ? <a href={c.url} target="_blank" rel="noreferrer noopener" className="text-brand-700 underline">{c.external_id || c.title || 'Mở liên kết'}</a> : (c.external_id || '—')}</div>
              {c.title && <div className="max-w-[16rem] truncate text-xs text-ink-500">{c.title}</div>}
            </Td>
            <Td>{fmtDate(c.post_date)}</Td>
            <Td right>{fmtNum(c.views)}</Td>
            <Td right><span title={`${fmtNum(c.likes)} thích · ${fmtNum(c.comments)} bình luận · ${fmtNum(c.shares)} chia sẻ`}>{fmtPct(c.engagement, 2)}</span></Td>
            <Td right>{fmtNum(c.orders)}</Td>
            <Td right>{fmtNum(c.gmv)}</Td>
            <Td><Badge tone={c.source === 'import' ? 'blue' : 'gray'}>{c.source_label}</Badge></Td>
            <Td><StatusTag kind="content" value={c.status} /></Td>
            <Td right>
              {canWrite && live(c.booking_status) && (
                <div className="flex items-center justify-end gap-1">
                  {c.status === 'posted' && <Button size="sm" variant="secondary" onClick={() => setVerify({ item: c, to: 'verified' })}><CheckCircle2 className="h-3.5 w-3.5" />Xác minh</Button>}
                  <ActionMenu label="Thao tác khác với nội dung" actions={[
                    c.status === 'verified' && { label: 'Bỏ xác minh', icon: Undo2, onSelect: () => setVerify({ item: c, to: 'posted' }) },
                    c.status !== 'verified' && { label: 'Sửa nội dung', icon: Pencil, onSelect: () => onEdit(c) },
                    c.status !== 'verified' && { label: 'Xóa nội dung', icon: Trash2, danger: true, onSelect: () => setDel(c) },
                  ]} />
                </div>
              )}
            </Td>
          </tr>
        ))}
      </Table>
      {verifyTarget && (
        <ConfirmModal title={verifyTarget.to === 'verified' ? 'Xác minh nội dung' : 'Bỏ xác minh'} confirmLabel={verifyTarget.to === 'verified' ? 'Xác minh' : 'Bỏ xác minh'}
          loading={status.isPending} error={status.error} onClose={() => { setVerify(null); status.reset() }} onConfirm={() => status.mutate({ item: verifyTarget.item, to: verifyTarget.to })}>
          {verifyTarget.to === 'verified'
            ? <p>Xác nhận số liệu ({fmtNum(verifyTarget.item.views)} lượt xem, {fmtNum(verifyTarget.item.orders)} đơn, GMV {fmtVnd(verifyTarget.item.gmv)}) đã đối chiếu với nguồn. <strong>Hoa hồng của booking được tính trên GMV này</strong>; số liệu sẽ bị khóa cho đến khi bỏ xác minh.</p>
            : <p>Nội dung quay lại trạng thái Đã đăng: hoa hồng trên GMV này không còn được tính và số liệu sửa lại được.</p>}
        </ConfirmModal>
      )}
      {delTarget && (
        <ConfirmModal title="Xóa nội dung" confirmLabel="Xóa nội dung" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => { setDel(null); remove.reset() }} onConfirm={() => remove.mutate(delTarget)}>
          <p>Xóa nội dung <strong>{delTarget.external_id || delTarget.title || delTarget.type_label}</strong>. Số liệu của nó sẽ không còn trong báo cáo. Booking, thanh toán và các nội dung khác được giữ nguyên.</p>
          {delTarget.source === 'import' && <p className="mt-2 text-amber-800">Nội dung này đến từ file đã nhập; nhập lại file sẽ tạo lại nó.</p>}
        </ConfirmModal>
      )}
    </>
  )
}

// ---------------------------------------------------------------- payments
export function PaymentTable({ items, canWrite, showKoc, onChanged, onEdit }:
  { items: Payment[]; canWrite: boolean; showKoc?: boolean; onChanged: (msg: string, warnings?: string[]) => void; onEdit: (p: Payment) => void }) {
  const [payTarget, setPay] = useState<Payment | null>(null)
  const [cancelTarget, setCancel] = useState<Payment | null>(null)
  const [reverseTarget, setReverse] = useState<Payment | null>(null)
  const cancel = useMutation({ meta: { success: 'Đã hủy khoản thanh toán.' },
    mutationFn: (p: Payment) => post<Payment>(`/marketing/payments/${p.id}/cancel`, { version: p.version }),
    onSuccess: () => { setCancel(null); onChanged('Đã hủy khoản chờ trả (vẫn còn trong lịch sử).') },
  })
  const reverse = useMutation({ meta: { success: 'Đã đảo khoản thanh toán.' },
    mutationFn: (p: Payment) => post<Payment>(`/marketing/payments/${p.id}/reverse`, {}),
    onSuccess: () => { setReverse(null); onChanged('Đã ghi nhận khoản hoàn lại đảo khoản đã trả.') },
  })
  if (!items.length) return <Empty>Chưa có khoản thanh toán nào.</Empty>
  const head = [
    { label: 'Hạn trả' }, { label: 'Ngày trả' }, ...(showKoc ? [{ label: 'KOC / chiến dịch' }] : []), { label: 'Loại' }, { label: 'Số tiền', right: true },
    { label: 'Hình thức / tham chiếu' }, { label: 'Trạng thái' }, { label: 'Thao tác', right: true },
  ]
  return (
    <>
      <Table paginate unit="khoản" pageParam="p102" head={head}>
        {items.map((p) => {
          const refund = p.kind === 'refund'
          return (
            <tr key={p.id} className={p.status === 'cancelled' ? 'text-ink-500' : ''}>
              <Td className={p.overdue ? 'font-medium text-rose-700' : ''}>{fmtDate(p.due_date)}</Td>
              <Td>{fmtDate(p.paid_date)}</Td>
              {showKoc && <Td><div className="font-medium">{p.koc_name}</div><div className="text-xs text-ink-500">{p.campaign_code}</div></Td>}
              <Td>{p.kind_label}{p.reverses_id && <div className="text-xs text-ink-500">đảo khoản đã trả</div>}</Td>
              <Td right className={refund ? 'text-rose-600' : ''}>{refund ? '−' : ''}{fmtNum(p.amount)}</Td>
              <Td><div className="max-w-[14rem] truncate">{p.method || '—'}</div><div className="max-w-[14rem] truncate text-xs text-ink-500">{p.reference}</div></Td>
              <Td><div className="flex flex-wrap items-center gap-1"><StatusTag kind="payment" value={p.status} />{p.overdue && <Badge tone="red">Quá hạn</Badge>}</div></Td>
              <Td right>
                {canWrite && live(p.booking_status) && (
                  <div className="flex justify-end gap-1">
                      {p.status === 'pending' && <Button size="sm" onClick={() => setPay(p)}><Wallet className="h-3.5 w-3.5" />Đã trả</Button>}
                      <ActionMenu label="Thao tác khác với khoản thanh toán" actions={[
                        p.status === 'pending' && { label: 'Sửa khoản', icon: Pencil, onSelect: () => onEdit(p) },
                        p.status === 'pending' && { label: 'Hủy khoản', icon: Ban, danger: true, onSelect: () => setCancel(p) },
                        p.status === 'paid' && !refund && { label: 'Hoàn lại', icon: RotateCcw, danger: true, onSelect: () => setReverse(p) },
                      ]} />
                    </div>
                )}
              </Td>
            </tr>
          )
        })}
      </Table>
      {payTarget && <PayModal payment={payTarget} onClose={() => setPay(null)} onSaved={(p) => { setPay(null); onChanged('Đã ghi nhận khoản đã trả.', p.warnings) }} />}
      {cancelTarget && (
        <ConfirmModal title="Hủy khoản chờ trả" confirmLabel="Hủy khoản" variant="danger" loading={cancel.isPending} error={cancel.error} onClose={() => { setCancel(null); cancel.reset() }} onConfirm={() => cancel.mutate(cancelTarget)}>
          Khoản {cancelTarget.kind_label.toLowerCase()} {fmtVnd(cancelTarget.amount)} chuyển sang Đã hủy và không còn tính vào lịch thanh toán. Bản ghi vẫn được giữ trong lịch sử.
        </ConfirmModal>
      )}
      {reverseTarget && (
        <ConfirmModal title="Hoàn lại khoản đã trả" confirmLabel="Ghi nhận hoàn lại" variant="danger" loading={reverse.isPending} error={reverse.error} onClose={() => { setReverse(null); reverse.reset() }} onConfirm={() => reverse.mutate(reverseTarget)}>
          <p>Khoản đã trả {fmtVnd(reverseTarget.amount)} không sửa hay xóa được. Hệ thống sẽ thêm một khoản <strong>hoàn lại</strong> cùng số tiền (ngày hôm nay) để đảo; khoản gốc giữ nguyên trong lịch sử và số còn phải trả tăng lại tương ứng.</p>
          <p className="mt-2">Chỉ làm vậy khi tiền thực sự đã được KOC hoàn lại hoặc khoản đã ghi nhận nhầm.</p>
        </ConfirmModal>
      )}
    </>
  )
}
