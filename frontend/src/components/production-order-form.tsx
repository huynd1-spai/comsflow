import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Button, ErrorBox, Field, Modal } from './ui'
import { addDays, toInt, today, useLookups } from './production-parts'
import type { OrderInput, ProductionOrder } from './production-model'
import { ApiError, post, put } from '../lib/api'
import { fmtVnd } from '../lib/format'

interface Row { product_code: string; variation: string; qty: string; cost: string; note: string }
const blank = (): Row => ({ product_code: '', variation: '', qty: '', cost: '0', note: '' })

/** Create / edit a DRAFT production order. Issued orders cannot be edited here (they only accept 'Điều chỉnh'). */
export function OrderFormModal({ order, onClose, onSaved }: { order: ProductionOrder | null; onClose: () => void; onSaved: (o: ProductionOrder, created: boolean) => void }) {
  const qc = useQueryClient()
  const lk = useLookups()
  const [supplier, setSupplier] = useState(order?.supplier_partner_id ?? '')
  const [warehouse, setWarehouse] = useState(order?.warehouse_id ? String(order.warehouse_id) : '')
  const [start, setStart] = useState(order?.planned_start ?? today())
  const [due, setDue] = useState(order?.due_date ?? addDays(today(), 14))
  const [note, setNote] = useState(order?.note ?? '')
  const [rows, setRows] = useState<Row[]>(order ? order.lines.map((l) => ({ product_code: l.product_code, variation: l.variation, qty: String(l.qty_ordered), cost: String(l.unit_cost), note: l.note })) : [blank()])
  const [localErr, setLocalErr] = useState<string[]>([])

  const parsed = rows.map((r) => ({ ...r, q: toInt(r.qty), c: toInt(r.cost || '0') }))
  const total = parsed.reduce((a, r) => a + (Number.isFinite(r.q) && Number.isFinite(r.c) ? r.q * r.c : 0), 0)

  const save = useMutation({
    mutationFn: (body: OrderInput) => (order ? put<ProductionOrder>(`/production/orders/${order.id}`, { ...body, version: order.version }) : post<ProductionOrder>('/production/orders', body)),
    onSuccess: (o) => { void qc.invalidateQueries({ queryKey: ['production'] }); onSaved(o, !order) },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })

  function submit(ev: React.FormEvent) {
    ev.preventDefault()
    const errs: string[] = []
    parsed.forEach((r, i) => {
      if (!r.product_code.trim()) errs.push(`Dòng ${i + 1}: chọn hoặc nhập mã sản phẩm.`)
      if (!Number.isFinite(r.q) || r.q < 1) errs.push(`Dòng ${i + 1}: số lượng phải là số nguyên từ 1.`)
      if (!Number.isFinite(r.c) || r.c < 0) errs.push(`Dòng ${i + 1}: đơn giá không hợp lệ.`)
    })
    if (due && start && due < start) errs.push('Hạn giao phải sau hoặc bằng ngày bắt đầu.')
    setLocalErr(errs)
    if (errs.length) return
    save.mutate({
      supplier_partner_id: supplier || null, warehouse_id: warehouse ? Number(warehouse) : null, planned_start: start || null, due_date: due || null, note,
      lines: parsed.map((r) => ({ product_code: r.product_code.trim().toUpperCase(), variation: r.variation, qty_ordered: r.q, unit_cost: r.c, note: r.note })),
    })
  }
  const set = (i: number, patch: Partial<Row>) => setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...patch } : r)))

  return (
    <Modal open wide title={order ? `Sửa lệnh ${order.number}` : 'Tạo lệnh sản xuất'} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button type="submit" form="po-form" loading={save.isPending}>{order ? 'Lưu thay đổi' : 'Lưu lệnh Nháp'}</Button></>}>
      <form id="po-form" onSubmit={submit} className="space-y-4" noValidate>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Nhà cung cấp / xưởng" hint={lk.data && lk.data.suppliers.length === 0 ? 'Chưa có NCC: thêm đối tác loại NCC ở Dữ liệu gốc. Bắt buộc có NCC khi phát hành.' : 'Đối tác loại NCC trong Dữ liệu gốc.'}>
            <select value={supplier} onChange={(e) => setSupplier(e.target.value)}>
              <option value="">— Chưa chọn —</option>
              {lk.data?.suppliers.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.code})</option>)}
            </select>
          </Field>
          <Field label="Kho nhận hàng">
            <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)}>
              <option value="">— Chưa chọn —</option>
              {lk.data?.warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </Field>
          <Field label="Ngày bắt đầu dự kiến"><input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
          <Field label="Hạn giao" hint="Bắt buộc khi phát hành."><input type="date" value={due} min={start} onChange={(e) => setDue(e.target.value)} /></Field>
        </div>
        <Field label="Ghi chú"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>

        <div>
          <div className="mb-1 flex items-center justify-between"><h4 className="text-sm font-semibold">Sản phẩm đặt sản xuất</h4>
            <Button type="button" size="sm" variant="secondary" onClick={() => setRows((r) => [...r, blank()])}><Plus className="h-4 w-4" />Thêm dòng</Button></div>
          <datalist id="po-products">{lk.data?.products.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}</datalist>
          <div className="space-y-2">
            {rows.map((r, i) => (
              <div key={i} className="grid grid-cols-2 gap-2 rounded-lg border border-ink-100 p-2 sm:grid-cols-[1.2fr_1fr_0.8fr_1fr_1.2fr_auto]">
                <label className="field block"><span>Mã sản phẩm</span><input list="po-products" value={r.product_code} onChange={(e) => set(i, { product_code: e.target.value })} aria-label={`Mã sản phẩm dòng ${i + 1}`} /></label>
                <label className="field block"><span>Phân loại</span><input value={r.variation} onChange={(e) => set(i, { variation: e.target.value })} aria-label={`Phân loại dòng ${i + 1}`} /></label>
                <label className="field block"><span>Số lượng</span><input inputMode="numeric" className="num text-right" value={r.qty} onChange={(e) => set(i, { qty: e.target.value })} aria-label={`Số lượng dòng ${i + 1}`} /></label>
                <label className="field block"><span>Đơn giá thỏa thuận</span><input inputMode="numeric" className="num text-right" value={r.cost} onChange={(e) => set(i, { cost: e.target.value })} aria-label={`Đơn giá dòng ${i + 1}`} /></label>
                <label className="field block"><span>Ghi chú</span><input value={r.note} onChange={(e) => set(i, { note: e.target.value })} aria-label={`Ghi chú dòng ${i + 1}`} /></label>
                <div className="flex items-end"><Button type="button" size="sm" variant="ghost" aria-label={`Xóa dòng ${i + 1}`} disabled={rows.length === 1} onClick={() => setRows((rs) => rs.filter((_, k) => k !== i))}><Trash2 className="h-4 w-4" /></Button></div>
              </div>
            ))}
          </div>
          <div className="mt-2 text-right text-sm">Giá trị đặt hàng: <b className="num">{fmtVnd(total)}</b></div>
        </div>

        {localErr.length > 0 && <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><ul className="list-disc pl-5">{localErr.map((e) => <li key={e}>{e}</li>)}</ul></div>}
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}
