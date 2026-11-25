import { useMutation, useQuery } from '@tanstack/react-query'
import { Link2, Plus, Trash2, Unlink } from 'lucide-react'
import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { BOOKING_LIVE, isoToday, toInt, type SampleList, type SampleOrder } from '../../components/marketing-model'
import { NumField, ConfirmModal, DataNote, Flash, ReadOnlyNote, bookingLabel, useBookingList, useCampaignList, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { del, get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

interface Line { code: string; variation: string; qty: string; price: string }
const emptyLine = (): Line => ({ code: '', variation: '', qty: '1', price: '' })

function CreateOrderModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const id = useId()
  const bookings = useBookingList({})
  const products = useQuery({ queryKey: ['marketing', 'pickers', 'products'], queryFn: () => get<{ code: string; name: string }[]>('/master/products'), staleTime: 60_000 })
  const warehouses = useQuery({ queryKey: ['marketing', 'pickers', 'warehouses'], queryFn: () => get<{ id: number; name: string }[]>('/master/warehouses'), staleTime: 60_000 })
  const [booking, setBooking] = useState('')
  const [date, setDate] = useState(isoToday())
  const [wh, setWh] = useState('')
  const [phone, setPhone] = useState('')
  const [address, setAddress] = useState('')
  const [note, setNote] = useState('')
  const [lines, setLines] = useState<Line[]>([emptyLine()])
  const live = (bookings.data ?? []).filter((b) => (BOOKING_LIVE as string[]).includes(b.status))
  const save = useMutation({
    mutationFn: () => post(`/marketing/bookings/${booking}/samples/order`, {
      date, warehouse_id: wh ? Number(wh) : null, phone: phone.trim(), address: address.trim(), note: note.trim(),
      lines: lines.filter((l) => l.code.trim()).map((l) => ({ product_code: l.code.trim(), variation: l.variation.trim(), quantity: toInt(l.qty), unit_price: toInt(l.price) })),
    }),
    onSuccess: onSaved,
  })
  const setLine = (i: number, k: keyof Line, v: string) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, [k]: v } : l)))
  return (
    <Modal open wide title="Tạo đơn hàng mẫu cho KOC" onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending} disabled={!booking}>Tạo đơn nội bộ</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-4">
        <Notice tone="info">Hệ thống tạo một <strong>đơn nội bộ (Nháp)</strong> trong Đơn hàng, mục đích "Gửi mẫu KOC …", giá vốn lấy theo bảng giá vốn hiện có. Xác nhận / hoàn thành đơn ở Đơn hàng &gt; Đơn sỉ &amp; nội bộ.</Notice>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Booking *" hint="Chỉ booking Đã chốt / Đang thực hiện / Đã giao.">
            <select value={booking} onChange={(e) => setBooking(e.target.value)} required><option value="">— Chọn booking —</option>{live.map((b) => <option key={b.id} value={b.id}>{bookingLabel(b)}</option>)}</select>
          </Field>
          <Field label="Ngày đơn *"><input type="date" value={date} onChange={(e) => setDate(e.target.value)} required /></Field>
          <Field label="Kho xuất"><select value={wh} onChange={(e) => setWh(e.target.value)}><option value="">— Chưa chọn —</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></Field>
          <Field label="SĐT nhận" hint="Để trống sẽ lấy SĐT của KOC."><input value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={40} /></Field>
        </div>
        <Field label="Địa chỉ nhận" hint="Để trống sẽ lấy địa chỉ của KOC."><input value={address} onChange={(e) => setAddress(e.target.value)} maxLength={400} /></Field>
        <fieldset className="space-y-2 rounded-lg border border-ink-100 p-3">
          <legend className="px-1 text-xs font-medium text-ink-500">Sản phẩm gửi mẫu</legend>
          <datalist id={`${id}-products`}>{(products.data ?? []).map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}</datalist>
          {lines.map((l, i) => (
            <div key={i} className="grid grid-cols-12 items-end gap-2">
              <label className="field col-span-5 block sm:col-span-4"><span>Mã sản phẩm</span><input list={`${id}-products`} value={l.code} onChange={(e) => setLine(i, 'code', e.target.value.toUpperCase())} maxLength={60} aria-label={`Mã sản phẩm dòng ${i + 1}`} /></label>
              <label className="field col-span-7 block sm:col-span-4"><span>Phân loại</span><input value={l.variation} onChange={(e) => setLine(i, 'variation', e.target.value)} placeholder="VD: Set bộ" aria-label={`Phân loại dòng ${i + 1}`} /></label>
              <div className="col-span-4 sm:col-span-1"><NumField label="SL" value={l.qty} onChange={(v) => setLine(i, 'qty', v)} /></div>
              <div className="col-span-6 sm:col-span-2"><NumField label="Đơn giá" value={l.price} onChange={(v) => setLine(i, 'price', v)} /></div>
              <button type="button" className="col-span-2 mb-6 rounded p-2 text-rose-600 hover:bg-rose-50 sm:col-span-1" aria-label={`Xóa dòng ${i + 1}`} disabled={lines.length === 1} onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></button>
            </div>
          ))}
          <Button type="button" size="sm" variant="secondary" onClick={() => setLines((ls) => [...ls, emptyLine()])} disabled={lines.length >= 20}><Plus className="h-3.5 w-3.5" />Thêm dòng</Button>
        </fieldset>
        <Field label="Ghi chú"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

function LinkOrderModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const bookings = useBookingList({})
  const avail = useQuery({ queryKey: ['marketing', 'samples', 'available'], queryFn: () => get<SampleOrder[]>('/marketing/samples/available-orders') })
  const [booking, setBooking] = useState('')
  const [order, setOrder] = useState('')
  const live = (bookings.data ?? []).filter((b) => (BOOKING_LIVE as string[]).includes(b.status))
  const save = useMutation({ mutationFn: () => post(`/marketing/bookings/${booking}/samples/link`, { order_id: order }), onSuccess: onSaved })
  return (
    <Modal open title="Gắn đơn nội bộ có sẵn vào booking" onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button loading={save.isPending} disabled={!booking || !order} onClick={() => save.mutate()}>Gắn đơn</Button></>)}>
      <div className="space-y-3">
        <Notice tone="info">Chỉ gắn được đơn nội bộ chưa hủy có mục đích chứa "KOC" và chưa gắn booking khác.</Notice>
        <Field label="Booking *"><select value={booking} onChange={(e) => setBooking(e.target.value)}><option value="">— Chọn booking —</option>{live.map((b) => <option key={b.id} value={b.id}>{bookingLabel(b)}</option>)}</select></Field>
        <Field label="Đơn nội bộ *" hint={avail.data && avail.data.length === 0 ? 'Không có đơn nội bộ KOC nào chưa gắn. Tạo đơn ở Đơn hàng với mục đích "Gửi mẫu KOC …".' : undefined}>
          <select value={order} onChange={(e) => setOrder(e.target.value)}><option value="">— Chọn đơn —</option>{(avail.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.number} · {fmtDate(o.date)} · {o.purpose}</option>)}</select>
        </Field>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}

export default function Samples() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const camps = useCampaignList()
  const [campaign, setCampaign] = useState('')
  const list = useQuery({ queryKey: ['marketing', 'samples', campaign], queryFn: () => get<SampleList>('/marketing/samples', { campaign_id: campaign || undefined }) })
  const [creating, setCreating] = useState(false)
  const [linking, setLinking] = useState(false)
  const [unlinkTarget, setUnlink] = useState<{ id: string; number: string } | null>(null)
  const unlink = useMutation({ mutationFn: (id: string) => del(`/marketing/samples/${id}`), onSuccess: () => { setUnlink(null); flash.ok('Đã gỡ liên kết. Đơn nội bộ vẫn còn trong Đơn hàng.'); invalidate() } })
  const t = list.data?.totals

  return (
    <>
      <PageHeader title="Đơn hàng mẫu" subtitle="Đơn nội bộ gửi mẫu cho KOC, gắn với booking để biết đã gửi gì và giá vốn bao nhiêu."
        actions={canWrite ? <><Button variant="secondary" onClick={() => setLinking(true)}><Link2 className="h-4 w-4" />Gắn đơn có sẵn</Button><Button onClick={() => setCreating(true)}><Plus className="h-4 w-4" />Tạo đơn mẫu</Button></> : undefined} />
      <div className="space-y-4">
        {!canWrite && <ReadOnlyNote />}
        <Flash items={flash.items} />
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Đơn mẫu" value={fmtNum(t?.links ?? 0)} /><Stat label="Số lượng sản phẩm" value={fmtNum(t?.qty ?? 0)} />
          <Stat label="Giá vốn hàng mẫu" value={fmtVnd(t?.cogs ?? 0)} sub="Tham khảo; không nằm trong ngân sách tiền mặt" />
          <Stat label="Đơn thiếu giá vốn" value={fmtNum(t?.missing_cost ?? 0)} tone={t?.missing_cost ? 'bad' : undefined} sub={t?.missing_cost ? 'Bổ sung giá vốn trong Tài chính > Giá vốn' : undefined} />
        </div>
        <Card padded={false}>
          <div className="p-4"><label className="field block max-w-sm"><span>Chiến dịch</span><select value={campaign} onChange={(e) => setCampaign(e.target.value)}><option value="">Tất cả chiến dịch</option>{(camps.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}</select></label></div>
          {list.isLoading && <Spinner />}
          <div className="px-4 pb-3"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
          {!list.isLoading && (list.data?.items.length ?? 0) === 0 && <div className="p-4"><Empty>Chưa có đơn mẫu nào gắn với booking.</Empty></div>}
          {(list.data?.items.length ?? 0) > 0 && (
            <Table head={[{ label: 'Số đơn' }, { label: 'Ngày' }, { label: 'KOC / chiến dịch' }, { label: 'Sản phẩm' }, { label: 'SL', right: true }, { label: 'Giá vốn', right: true }, { label: 'Trạng thái đơn' }, { label: 'Thao tác', right: true }]}>
              {list.data!.items.map((s) => (
                <tr key={s.id}>
                  <Td><Link to="/orders/sales" className="font-medium text-brand-700 underline">{s.order?.number}</Link></Td><Td>{fmtDate(s.order?.date)}</Td>
                  <Td><div className="font-medium">{s.koc_name}</div><div className="text-xs text-ink-500">{s.campaign_code}</div></Td>
                  <Td><div className="max-w-[16rem] text-xs">{s.order?.lines.map((l) => `${l.product_code}${l.variation ? ` (${l.variation})` : ''} × ${l.quantity}`).join(', ')}</div></Td>
                  <Td right>{fmtNum(s.order?.qty)}</Td>
                  <Td right>{s.order?.missing_cost ? <Badge tone="amber">Thiếu giá vốn</Badge> : fmtNum(s.order?.cogs)}</Td>
                  <Td><Badge tone={s.order?.status === 'completed' ? 'green' : s.order?.status === 'cancelled' ? 'gray' : s.order?.status === 'confirmed' ? 'blue' : 'amber'}>{s.order?.status_label}</Badge></Td>
                  <Td right>{canWrite && <Button size="sm" variant="ghost" aria-label={`Gỡ liên kết ${s.order?.number}`} onClick={() => { unlink.reset(); setUnlink({ id: s.id, number: s.order?.number ?? '' }) }}><Unlink className="h-3.5 w-3.5" />Gỡ</Button>}</Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <DataNote>Đơn mẫu là đơn nội bộ của mô-đun Đơn hàng (chưa tính vào P&amp;L Tài chính trong phiên bản này). Giá vốn tính tại thời điểm tạo đơn từ bảng giá vốn.</DataNote>
      </div>
      {creating && <CreateOrderModal onClose={() => setCreating(false)} onSaved={() => { setCreating(false); flash.ok('Đã tạo đơn nội bộ (Nháp) và gắn vào booking.'); invalidate() }} />}
      {linking && <LinkOrderModal onClose={() => setLinking(false)} onSaved={() => { setLinking(false); flash.ok('Đã gắn đơn vào booking.'); invalidate() }} />}
      {unlinkTarget && <ConfirmModal title="Gỡ liên kết đơn mẫu" confirmLabel="Gỡ liên kết" variant="danger" loading={unlink.isPending} error={unlink.error} onClose={() => setUnlink(null)} onConfirm={() => unlink.mutate(unlinkTarget.id)}>Gỡ đơn <strong>{unlinkTarget.number}</strong> khỏi booking. Đơn nội bộ và booking đều được giữ nguyên; chỉ mất liên kết theo dõi mẫu.</ConfirmModal>}
    </>
  )
}
