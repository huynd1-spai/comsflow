import { useMutation, useQuery } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useId, useState } from 'react'
import { get, post, put } from '../lib/api'
import { fmtDate, fmtVnd } from '../lib/format'
import { isoToday, onlyDigits, toInt, type Booking, type SampleOrder } from './marketing-model'
import { KocPicker } from './marketing-koc-forms'
import { SAMPLE_STATUSES, SOURCE_LABEL, type Family, type SampleRow } from './marketing-ref-model'
import { campaignText, useBookingList } from './marketing-ui'
import { Button, ErrorBox, Field, Modal, Notice } from './ui'

interface Line { sku: string; code: string; color: string; size: string; qty: string; cost: string }
const emptyLine = (): Line => ({ sku: '', code: '', color: '', size: '', qty: '1', cost: '' })
const money = (v: number | undefined) => (v ? String(v) : '')

const bookingOption = (b: Booking) => `${campaignText(b)} · ${fmtDate(b.booked_at)} · ${b.status_label}`

export function SampleFormModal({ sample, onClose, onSaved }: { sample: SampleRow | null; onClose: () => void; onSaved: (s: SampleRow) => void }) {
  const id = useId()
  const [f, setF] = useState({
    koc: sample?.koc_id ?? '', booking: sample?.booking_id ?? '', status: sample?.status ?? 'Chờ duyệt', source: sample && !sample.booking_id ? sample.source_type : '',
    warehouse: sample?.warehouse_id ? String(sample.warehouse_id) : '', carrier: sample?.carrier ?? '', tracking: sample?.tracking ?? '', created: sample?.created_date ?? isoToday(),
    ship: sample?.ship_date ?? '', delivered: sample?.delivered_date ?? '', ship_cost: money(sample?.ship_cost), packing: money(sample?.packing_cost), other: money(sample?.other_cost),
    phone: sample?.phone ?? '', address: sample?.address ?? '', code: sample?.code ?? '', notes: sample?.notes ?? '',
  })
  const hasLiveOrder = !!sample?.order && sample.order.status !== 'cancelled'
  const [createOrder, setCreateOrder] = useState(!sample)
  const [lines, setLines] = useState<Line[]>(() => sample?.items.map((i) => ({ sku: i.sku_code, code: i.product_code, color: i.color, size: i.size, qty: String(i.qty), cost: i.unit_cost == null ? '' : String(i.unit_cost) })) ?? [emptyLine()])
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }))
  const setLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)))
  const bookings = useBookingList({ koc_id: f.koc || undefined })
  const mine = f.koc ? (bookings.data ?? []).filter((b) => b.koc_partner_id === f.koc && (b.status !== 'cancelled' || b.id === f.booking)) : []
  const families = useQuery({ queryKey: ['marketing', 'products', '', ''], queryFn: () => get<{ items: Family[] }>('/marketing/products') })
  const warehouses = useQuery({ queryKey: ['marketing', 'warehouses'], queryFn: () => get<{ id: number; code: string; name: string }[]>('/master/warehouses'), staleTime: 60_000 })
  const variants = (families.data?.items ?? []).flatMap((p) => p.variants.map((v) => ({ ...v, product: p.code, name: p.name })))

  function pickSku(i: number, value: string) {
    const v = variants.find((x) => x.sku_code === value.trim().toUpperCase())
    if (v) setLine(i, { sku: v.sku_code, code: v.product, color: v.color || v.variation, size: v.size, cost: v.unit_cost == null ? '' : String(v.unit_cost) })
    else setLine(i, { sku: value, code: '', color: '', size: '' })
  }

  const save = useMutation({ meta: { success: 'Đã lưu đơn hàng mẫu.' },
    mutationFn: () => {
      const body = {
        koc_partner_id: f.koc, booking_id: f.booking || null, source_type: f.booking ? null : f.source || null, code: f.code,
        // keep the agency snapshot of an existing sample unless the KOC or booking changes (then the server derives it again)
        agency_partner_id: sample && f.koc === sample.koc_id && f.booking === (sample.booking_id ?? '') ? sample.agency_partner_id : null, status: f.status,
        warehouse_id: f.warehouse ? Number(f.warehouse) : null, carrier: f.carrier, tracking: f.tracking, created_date: f.created, ship_date: f.ship || null, delivered_date: f.delivered || null,
        ship_cost: toInt(f.ship_cost), packing_cost: toInt(f.packing), other_cost: toInt(f.other), phone: f.phone, address: f.address, notes: f.notes, create_order: !hasLiveOrder && createOrder, version: sample?.version,
        items: lines.filter((l) => l.sku.trim() || l.code.trim()).map((l) => ({ sku_code: l.sku.trim(), product_code: l.code.trim(), color: l.color, size: l.size, qty: toInt(l.qty), unit_cost: l.cost === '' ? null : Number(l.cost) })),
      }
      return sample ? put<SampleRow>(`/marketing/samples/${sample.id}`, body) : post<SampleRow>('/marketing/samples', body)
    },
    onSuccess: onSaved,
  })
  const total = lines.reduce((a, l) => a + toInt(l.qty) * toInt(l.cost), 0) + toInt(f.ship_cost) + toInt(f.packing) + toInt(f.other)

  return (
    <Modal open wide title={sample ? `Sửa đơn mẫu ${sample.code}` : 'Tạo đơn mẫu'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending} disabled={!f.koc}>{sample ? 'Lưu thay đổi' : 'Tạo đơn mẫu'}</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <KocPicker label="KOC nhận mẫu *" value={f.koc} onChange={(v) => setF((s) => ({ ...s, koc: v, booking: '' }))} required />
          <Field label="Booking liên quan (không bắt buộc)"><select value={f.booking} onChange={(e) => set('booking', e.target.value)} disabled={!f.koc}><option value="">— Không gắn booking —</option>{mine.map((b) => <option key={b.id} value={b.id}>{bookingOption(b)}</option>)}</select></Field>
          {!f.booking && <Field label="Nguồn booking"><select value={f.source} onChange={(e) => set('source', e.target.value)}><option value="">Theo hồ sơ KOC</option>{(['SHOP', 'AGENCY', 'ORGANIC'] as const).map((s) => <option key={s} value={s}>{SOURCE_LABEL[s]}</option>)}</select></Field>}
          <Field label="Trạng thái vận đơn"><select value={f.status} onChange={(e) => set('status', e.target.value)}>{SAMPLE_STATUSES.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Mã đơn mẫu" hint="Để trống sẽ tự tạo SM-…"><input value={f.code} onChange={(e) => set('code', e.target.value)} maxLength={60} /></Field>
          <Field label="Ngày tạo *"><input type="date" value={f.created} onChange={(e) => set('created', e.target.value)} required /></Field>
          <Field label="Ngày xuất kho"><input type="date" value={f.ship} min={f.created} onChange={(e) => set('ship', e.target.value)} /></Field>
          <Field label="Ngày giao"><input type="date" value={f.delivered} min={f.created} onChange={(e) => set('delivered', e.target.value)} /></Field>
          <Field label="Kho xuất"><select value={f.warehouse} onChange={(e) => set('warehouse', e.target.value)}><option value="">— Chưa chọn —</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.code} · {w.name}</option>)}</select></Field>
          <Field label="Hãng vận chuyển"><input value={f.carrier} onChange={(e) => set('carrier', e.target.value)} maxLength={120} /></Field>
          <Field label="Mã vận đơn"><input value={f.tracking} onChange={(e) => set('tracking', e.target.value)} maxLength={80} /></Field>
          <Field label="SĐT nhận"><input value={f.phone} onChange={(e) => set('phone', e.target.value)} maxLength={40} /></Field>
        </div>
        <Field label="Địa chỉ nhận"><input value={f.address} onChange={(e) => set('address', e.target.value)} maxLength={400} /></Field>

        <fieldset className="space-y-2 rounded-lg border border-ink-100 p-3">
          <legend className="px-1 text-xs font-medium text-ink-500">Sản phẩm gửi mẫu (giá vốn được chụp lại khi lưu)</legend>
          <datalist id={`${id}-skus`}>{variants.map((v) => <option key={v.sku_code} value={v.sku_code}>{`${v.name} · ${v.variation || `${v.color} ${v.size}`}`}</option>)}</datalist>
          {lines.map((l, i) => (
            <div key={i} className="grid grid-cols-12 items-end gap-2">
              <label className="field col-span-12 block sm:col-span-4"><span>SKU</span><input list={`${id}-skus`} value={l.sku} onChange={(e) => pickSku(i, e.target.value)} placeholder="Gõ để tìm SKU" /></label>
              <label className="field col-span-6 block sm:col-span-3"><span>{l.sku && l.code ? `Sản phẩm ${l.code}` : 'hoặc Mã sản phẩm'}</span><input value={l.code} onChange={(e) => setLine(i, { code: e.target.value })} aria-label="Mã sản phẩm" /></label>
              <label className="field col-span-6 block sm:col-span-2"><span>Phân loại</span><input value={[l.color, l.size].filter(Boolean).join(', ')} onChange={(e) => setLine(i, { color: e.target.value, size: '' })} aria-label="Màu, size" /></label>
              <label className="field col-span-4 block sm:col-span-1"><span>SL</span><input inputMode="numeric" value={l.qty} onChange={(e) => setLine(i, { qty: onlyDigits(e.target.value) })} /></label>
              <label className="field col-span-6 block sm:col-span-1"><span>Giá vốn</span><input inputMode="numeric" value={l.cost} onChange={(e) => setLine(i, { cost: onlyDigits(e.target.value) })} placeholder="Tự điền" aria-label="Giá vốn một sản phẩm" /></label>
              <button type="button" className="col-span-2 rounded p-2 text-rose-600 hover:bg-rose-50 sm:col-span-1" aria-label={`Xóa dòng ${i + 1}`} disabled={lines.length === 1} onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></button>
            </div>
          ))}
          <Button type="button" size="sm" variant="secondary" onClick={() => setLines((ls) => [...ls, emptyLine()])}><Plus className="h-3.5 w-3.5" />Thêm dòng</Button>
          <p className="text-xs text-ink-500">Để trống giá vốn: lấy giá ghi đè theo SKU, nếu không có thì theo bảng giá vốn.</p>
        </fieldset>

        <div className="grid gap-3 sm:grid-cols-3">
          {([['ship_cost', 'Phí ship thực tế (₫)'], ['packing', 'Chi phí đóng gói (₫)'], ['other', 'Chi phí khác (₫)']] as const).map(([k, label]) => <Field key={k} label={label}><input inputMode="numeric" value={f[k]} onChange={(e) => set(k, onlyDigits(e.target.value))} /></Field>)}
        </div>
        {hasLiveOrder ? <Notice tone="info">Đang gắn đơn nội bộ <strong>{sample!.order!.number}</strong> ({sample!.order!.status_label}). Trạng thái đơn đi theo trạng thái vận đơn khi mô-đun Đơn hàng cho phép.</Notice> : (
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={createOrder} onChange={(e) => setCreateOrder(e.target.checked)} />
            <span>Tạo đơn nội bộ ở Đơn hàng để trừ kho. Hàng được tính xuất kho khi đơn mẫu "Đã xuất kho" trở đi; hãy bỏ tích nếu hàng đã được xuất bằng đơn khác (tránh trừ hai lần).</span></label>
        )}
        <Field label="Ghi chú"><textarea rows={2} value={f.notes} onChange={(e) => set('notes', e.target.value)} /></Field>
        <div className="text-sm">Tổng chi phí đơn mẫu (theo giá đã nhập): <strong className="num">{fmtVnd(total)}</strong></div>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

export function LinkOrderModal({ onClose, onSaved }: { onClose: () => void; onSaved: (s: SampleRow) => void }) {
  const avail = useQuery({ queryKey: ['marketing', 'samples', 'available'], queryFn: () => get<SampleOrder[]>('/marketing/samples/available-orders') })
  const [order, setOrder] = useState('')
  const [koc, setKoc] = useState('')
  const [booking, setBooking] = useState('')
  const bookings = useBookingList({ koc_id: koc || undefined })
  const mine = koc ? (bookings.data ?? []).filter((b) => b.koc_partner_id === koc && b.status !== 'cancelled') : []
  const save = useMutation({ meta: { success: 'Đã liên kết đơn với đơn mẫu.' }, mutationFn: () => post<SampleRow>('/marketing/samples/link-order', { order_id: order, koc_partner_id: koc || null, booking_id: booking || null }), onSuccess: onSaved })
  return (
    <Modal open title="Gắn đơn nội bộ có sẵn" onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button loading={save.isPending} disabled={!order || !koc} onClick={() => save.mutate()}>Gắn đơn</Button></>)}>
      <div className="space-y-3">
        <Notice tone="info">Dành cho đơn nội bộ đã tạo ở Đơn hàng (mục đích chứa "KOC"). Dòng sản phẩm, phí ship và giá vốn được chép một lần sang đơn mẫu; đơn gốc không bị sửa.</Notice>
        <Field label="Đơn nội bộ *" hint={avail.data?.length === 0 ? 'Không có đơn nội bộ KOC nào chưa gắn.' : undefined}><select value={order} onChange={(e) => setOrder(e.target.value)}><option value="">— Chọn đơn —</option>{(avail.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.number} · {o.customer_name || o.purpose} · {o.qty} sp</option>)}</select></Field>
        <KocPicker value={koc} onChange={(v) => { setKoc(v); setBooking('') }} />
        <Field label="Booking (không bắt buộc)"><select value={booking} onChange={(e) => setBooking(e.target.value)} disabled={!koc}><option value="">— Không gắn —</option>{mine.map((b) => <option key={b.id} value={b.id}>{bookingOption(b)}</option>)}</select></Field>
        <ErrorBox error={avail.error ?? save.error} />
      </div>
    </Modal>
  )
}
