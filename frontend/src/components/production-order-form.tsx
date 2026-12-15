// Order editor: one row per code + colour, S/M/L/XL columns. New codes/colours can be typed right here;
// the new SKUs are only saved together with the order.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { ApiError, get, post, put } from '../lib/api'
import { fmtNum, fmtVnd } from '../lib/format'
import {
  GOODS_TYPES, PRIORITIES, SIZES, STATUSES, type ForecastTable, type Order, type Priority, type QuickLine, type Size,
} from './production-model'
import { dropOrderDraft, type OrderDraft } from './production-order-draft'
import { ProductThumb, useLookups } from './production-parts'
import { AddSkuModal } from './production-add-sku'
import { Button, ErrorBox, Field, Modal, Notice, problemOf, toast } from './ui'

interface Cell { lineId: number | null; variantId: number | null; qty: string; received: number; ordered: number; cost: number | null }
interface Group { key: string; sku: string; color: string; priority: Priority; goods: string; cells: Partial<Record<Size, Cell>> }

const groupKey = (sku: string, color: string) => `${sku.trim().toUpperCase()}\u0000${color.trim().toLowerCase()}`
const blankCell = (): Cell => ({ lineId: null, variantId: null, qty: '', received: 0, ordered: 0, cost: null })
const highest = (a: Priority, b: Priority) => (PRIORITIES.indexOf(a) >= PRIORITIES.indexOf(b) ? a : b)
const goodsOf = (a: string, b: string) => (a === b ? a : '__mixed__')

/** ISO instant <-> the Vietnam-time value of a datetime-local input. */
const toVnInput = (iso: string) => new Date(new Date(iso).getTime() + 7 * 3600_000).toISOString().slice(0, 16)
const fromVnInput = (v: string) => `${v}:00+07:00`

function initialGroups(order: Order | null, quick: QuickLine[]): Group[] {
  const groups = new Map<string, Group>()
  const put_ = (sku: string, color: string, size: Size, cell: Cell, priority: Priority, goods: string) => {
    const key = groupKey(sku, color)
    const g = groups.get(key)
    if (!g) groups.set(key, { key, sku, color, priority, goods, cells: { [size]: cell } })
    else { g.cells[size] = cell; g.priority = highest(g.priority, priority); g.goods = goodsOf(g.goods, goods) }
  }
  if (order) {
    for (const l of order.lines) put_(l.sku, l.color, l.size as Size, { lineId: l.id, variantId: l.variant_id, qty: String(l.qty), received: l.received, ordered: l.qty, cost: l.unit_cost || null }, l.priority, l.goods_type ?? '')
  } else {
    for (const l of quick) put_(l.sku, l.color, l.size, { ...blankCell(), variantId: l.variant_id, qty: String(l.qty) }, l.priority, l.goods_type ?? '')
  }
  return [...groups.values()]
}

/** `page` renders the same form inline on a normal page ("Lên đơn sản xuất"); without it the form is a dialog (editing from the list). */
export function OrderFormModal({ order, quick = [], resume = null, page = false, onClose, onSaved }:
  { order: Order | null; quick?: QuickLine[]; resume?: OrderDraft | null; page?: boolean; onClose: () => void; onSaved: (o: Order, created: boolean) => void }) {
  const qc = useQueryClient()
  const lk = useLookups()
  const table = useQuery({ queryKey: ['production', 'forecast'], queryFn: () => get<ForecastTable>('/production/forecast') })
  const catalogue = useMemo(() => table.data?.items ?? [], [table.data])
  const [code, setCode] = useState(resume?.code ?? order?.code ?? '')
  const [orderedAt, setOrderedAt] = useState(resume?.orderedAt ?? toVnInput(order?.ordered_at ?? new Date().toISOString()))
  const [supplier, setSupplier] = useState(resume?.supplier ?? order?.supplier ?? '')
  const [delivery, setDelivery] = useState(resume?.delivery ?? order?.delivery ?? '')
  const [requestedBy, setRequestedBy] = useState(resume?.requestedBy ?? order?.requested_by ?? '')
  const [status, setStatus] = useState(resume?.status ?? order?.status ?? 'Nháp')
  const [notes, setNotes] = useState(resume?.notes ?? order?.notes ?? '')
  const [groups, setGroups] = useState<Group[]>(() => (resume?.groups as Group[] | undefined) ?? initialGroups(order, quick))
  const [reason, setReason] = useState('')
  const [reopen, setReopen] = useState(false)
  const [showCost, setShowCost] = useState(false)
  const [addCode, setAddCode] = useState('')
  const [addColors, setAddColors] = useState('')
  const [addQty, setAddQty] = useState<Record<Size, string>>({ S: '', M: '', L: '', XL: '' })
  const [addPriority, setAddPriority] = useState<Priority>('THƯỜNG')
  const [errors, setErrors] = useState<string[]>([])

  const requester = requestedBy || (order ? '' : lk.data?.user_name ?? '')
  const frozen = !!order?.cancelled && !reopen
  // a new order is always a draft; only the confirmation gate moves it on (older orders keep their free statuses)
  const statusLocked = !order || (!order.confirmation && (order.status === 'Nháp' || !order.legacy))
  const codes = [...new Set(catalogue.map((v) => v.product_code))]
  const knownColors = [...new Set(catalogue.filter((v) => v.product_code === addCode.trim().toUpperCase()).map((v) => v.color))]
  const find = (sku: string, color: string, size: Size) => catalogue.find((v) => v.product_code === sku.toUpperCase() && v.color.toLowerCase() === color.toLowerCase() && v.size === size)

  const patchGroup = (key: string, p: Partial<Group>) => setGroups((gs) => gs.map((g) => (g.key === key ? { ...g, ...p } : g)))
  const setQty = (g: Group, size: Size, qty: string) => patchGroup(g.key, { cells: { ...g.cells, [size]: { ...(g.cells[size] ?? blankCell()), qty } } })
  const total = (size?: Size) => groups.reduce((n, g) => n + SIZES.filter((s) => !size || s === size).reduce((m, s) => m + (Number(g.cells[s]?.qty) || 0), 0), 0)
  const value = groups.reduce((n, g) => n + SIZES.reduce((m, s) => m + (Number(g.cells[s]?.qty) || 0) * (g.cells[s]?.cost ?? 0), 0), 0)

  function add() {
    const sku = addCode.trim().toUpperCase()
    const colors = [...new Map(addColors.split('\n').map((c) => c.trim()).filter(Boolean).map((c) => [c.toLowerCase(), c])).values()]
    const quantities = SIZES.filter((s) => addQty[s].trim() !== '' && addQty[s].trim() !== '0')
    if (!sku || !colors.length) return setErrors(['Nhập mã và ít nhất một màu (mỗi màu một dòng).'])
    if (!quantities.length || quantities.some((s) => !/^\d+$/.test(addQty[s].trim()))) return setErrors(['Nhập số lượng nguyên cho ít nhất một size.'])
    setErrors([])
    setGroups((current) => {
      const next = current.map((g) => ({ ...g, cells: { ...g.cells } }))
      for (const raw of colors) {
        const existing = catalogue.find((v) => v.product_code === sku && v.color.toLowerCase() === raw.toLowerCase())
        const color = existing?.color ?? raw
        let g = next.find((x) => x.key === groupKey(sku, color))
        if (!g) { g = { key: groupKey(sku, color), sku, color, priority: addPriority, goods: catalogue.find((v) => v.product_code === sku)?.goods_type ?? '', cells: {} }; next.push(g) }
        else g.priority = highest(g.priority, addPriority)
        for (const s of quantities) {
          const cell = g.cells[s] ?? blankCell()
          g.cells[s] = { ...cell, qty: String((Number(cell.qty) || 0) + Number(addQty[s])) }
        }
      }
      return next
    })
    setAddQty({ S: '', M: '', L: '', XL: '' })
    setAddColors('')
  }

  const save = useMutation({
    mutationFn: () => {
      const lines = groups.flatMap((g) => SIZES.flatMap((s) => {
        const c = g.cells[s]
        const qty = Number(c?.qty) || 0
        if (!c || (qty === 0 && c.received === 0)) return []
        const variantId = c.variantId ?? find(g.sku, g.color, s)?.id ?? null
        return [{
          id: c.lineId, variant_id: variantId, sku: g.sku, color: g.color, size: s, qty, priority: g.priority,
          // a row whose sizes differ keeps each saved value (field omitted)
          ...(g.goods === '__mixed__' ? {} : { goods_type: g.goods || null }),
          ...(c.cost != null ? { unit_cost: c.cost } : {}),
        }]
      }))
      // keep why a suggested order was made: the formula version and the suggested quantities at that moment
      const basis = !order && quick.length ? { source: 'forecast', formula_version: table.data?.policy.version, suggested: quick.map((l) => ({ variant_id: l.variant_id, qty: l.qty })) } : undefined
      const body = { code: code.trim() || null, ordered_at: fromVnInput(orderedAt), supplier, delivery: delivery || null, requested_by: requester, notes, status, lines, ...(basis ? { basis } : {}) }
      return order ? put<Order>(`/production/orders/${order.id}`, { version: order.version, reason, reopen, order: body }) : post<Order>('/production/orders', body)
    },
    onSuccess: (o) => { dropOrderDraft(); void qc.invalidateQueries({ queryKey: ['production'] }); onSaved(o, !order) },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })

  /** The new product is created in a dialog on top of this form (nothing typed here is lost) and then fills the add panel. */
  const [creatingSku, setCreatingSku] = useState(false)
  const skuCreated = (_msg: string, made?: { code: string; colors: string[] }) => {
    setCreatingSku(false)
    if (made) { setAddCode(made.code); setAddColors(made.colors.join('\n')) }
    toast.success('Đã tạo sản phẩm. Nhập số lượng theo size rồi bấm “Thêm các màu đã chọn”.')
  }

  function submit(ev: React.FormEvent) {
    ev.preventDefault()
    const errs: string[] = []
    if (!supplier.trim()) errs.push('Nhập nhà xưởng.')
    if (!requester.trim()) errs.push('Nhập người đặt lệnh.')
    if (!orderedAt) errs.push('Nhập ngày giờ lập lệnh.')
    let any = false
    for (const g of groups) for (const s of SIZES) {
      const c = g.cells[s]
      if (!c || c.qty.trim() === '') continue
      if (!/^\d+$/.test(c.qty.trim()) || Number(c.qty) > 1_000_000) errs.push(`${g.sku} ${g.color} ${s}: số lượng phải là số nguyên đến 1.000.000.`)
      else if (c.received > 0 && Number(c.qty) < Math.min(c.ordered, c.received)) errs.push(`${g.sku} ${g.color} ${s}: không giảm dưới ${Math.min(c.ordered, c.received)} (đã nhận).`)
      if (Number(c.qty) > 0) any = true
    }
    if (!any) errs.push('Lệnh cần ít nhất một mã–màu–size có số lượng lớn hơn 0.')
    if (order && reason.trim().length < 3) errs.push('Nhập lý do chỉnh sửa (ít nhất 3 ký tự).')
    setErrors(errs)
    if (!errs.length) save.mutate()
  }

  const dialogTitle = order ? `Chỉnh sửa ${order.code}` : 'Lập lệnh sản xuất'
  const footer = <><Button variant="secondary" onClick={onClose}>Đóng, không lưu</Button><Button type="submit" form="po-form" loading={save.isPending}>{order ? 'Lưu chỉnh sửa và nhật ký' : 'Lưu lệnh nháp'}</Button></>
  const content = (
    <>
      <form id="po-form" onSubmit={submit} className="space-y-4" noValidate>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Mã lệnh (để trống để sinh tự động)"><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="LSX-YYYYMMDD-01" maxLength={90} /></Field>
          <Field error={problemOf(errors, 'ngày giờ lập lệnh')} label="Ngày giờ lập lệnh (giờ Việt Nam)"><input type="datetime-local" value={orderedAt} onChange={(e) => setOrderedAt(e.target.value)} /></Field>
          <Field error={problemOf(errors, 'Nhập nhà xưởng')} label="Nhà xưởng" hint="Gõ tên mới sẽ tạo đối tác loại NCC khi lưu."><input list="po-suppliers" value={supplier} onChange={(e) => setSupplier(e.target.value)} maxLength={200} /></Field>
          <Field label="Ngày yêu cầu giao"><input type="date" value={delivery} onChange={(e) => setDelivery(e.target.value)} /></Field>
          <Field error={problemOf(errors, 'người đặt lệnh')} label="Người đặt lệnh"><input value={requester} onChange={(e) => setRequestedBy(e.target.value)} maxLength={200} /></Field>
          <Field label="Trạng thái nội bộ" hint={statusLocked ? 'Lưu nháp trước; sau đó dùng "Xác nhận sản xuất" (cần mẫu chốt cho từng dòng).' : undefined}>
            <select value={status} disabled={statusLocked} onChange={(e) => setStatus(e.target.value)}>{STATUSES.filter((s) => !order?.confirmation || s !== 'Nháp').map((s) => <option key={s}>{s}</option>)}</select></Field>
        </div>
        <datalist id="po-suppliers">{lk.data?.suppliers.map((s) => <option key={s.id} value={s.name} />)}</datalist>
        {order?.cancelled && <Notice tone="warning"><label className="flex items-center gap-2"><input type="checkbox" checked={reopen} onChange={(e) => setReopen(e.target.checked)} />Khôi phục phần chưa nhận trước khi sửa số lượng</label></Notice>}

        <div className="overflow-x-auto rounded-lg border border-ink-100">
          <table className="w-full min-w-[720px] text-sm">
            <thead><tr className="border-b border-ink-100 bg-ink-50 text-xs text-ink-500">
              {['Ảnh', 'Mã SP', 'Màu', 'Loại hàng', ...SIZES, 'Tổng', 'Ưu tiên', ''].map((h, i) => (SIZES as readonly string[]).includes(h)
                ? <th key={i} className={`size-${h} size-head px-1 py-2`}>{h}</th> : <th key={i} className="px-2 py-2 text-left">{h}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-ink-100">
              {groups.length === 0 && <tr><td colSpan={11} className="px-3 py-4 text-ink-500">Lệnh chưa có sản phẩm. Thêm mã / màu ở khung bên dưới.</td></tr>}
              {groups.map((g) => {
                const sample = catalogue.find((v) => v.product_code === g.sku && v.color.toLowerCase() === g.color.toLowerCase())
                return (
                  <tr key={g.key}>
                    <td className="px-2 py-1"><ProductThumb url={sample?.photo_url} source={sample?.photo_source} label={`${g.sku} ${g.color}`} /></td>
                    <td className="product-code px-2 py-1">{g.sku}</td>
                    <td className="color-name px-2 py-1">{g.color}</td>
                    <td className="px-2 py-1"><select disabled={frozen} aria-label={`Loại hàng ${g.sku} ${g.color}`} className="!w-28" value={g.goods} onChange={(e) => patchGroup(g.key, { goods: e.target.value })}>
                      <option value="">Chưa chọn</option>{g.goods === '__mixed__' && <option value="__mixed__">Khác nhau theo size</option>}{GOODS_TYPES.map((t) => <option key={t}>{t}</option>)}</select></td>
                    {SIZES.map((s) => (
                      <td key={s} className={`size-${s} px-1 py-1 align-top text-center`}>
                        <input disabled={frozen} inputMode="numeric" className={`size-input${(Number(g.cells[s]?.qty) || 0) > 0 ? ' has-quantity' : ''}`} aria-invalid={problemOf(errors, `${g.sku} ${g.color} ${s}:`) ? true : undefined} title={problemOf(errors, `${g.sku} ${g.color} ${s}:`)} aria-label={`${g.sku} ${g.color} ${s}`} value={g.cells[s]?.qty ?? ''} onChange={(e) => setQty(g, s, e.target.value)} />
                        {problemOf(errors, `${g.sku} ${g.color} ${s}:`) && <div role="alert" className="mt-0.5 max-w-28 text-[11px] font-medium text-danger">{problemOf(errors, `${g.sku} ${g.color} ${s}:`)!.split(': ').slice(1).join(': ')}</div>}
                        {!!g.cells[s]?.received && <div className="text-[11px] text-ink-500">đã nhận {fmtNum(g.cells[s]!.received)}</div>}
                        {showCost && !!(Number(g.cells[s]?.qty) || 0) && <input disabled={frozen} inputMode="numeric" className="num mt-1 !w-16 text-right text-xs" placeholder="đơn giá" aria-label={`Đơn giá ${g.sku} ${g.color} ${s}`} value={g.cells[s]?.cost ?? ''}
                          onChange={(e) => patchGroup(g.key, { cells: { ...g.cells, [s]: { ...g.cells[s]!, cost: e.target.value.trim() === '' ? null : Math.max(0, Math.round(Number(e.target.value) || 0)) } } })} />}
                      </td>
                    ))}
                    <td className="num px-2 py-1 text-[18px] font-extrabold">{fmtNum(SIZES.reduce((n, s) => n + (Number(g.cells[s]?.qty) || 0), 0))}</td>
                    <td className="px-2 py-1"><select disabled={frozen} aria-label={`Ưu tiên ${g.sku} ${g.color}`} className="!w-32" value={g.priority} onChange={(e) => patchGroup(g.key, { priority: e.target.value as Priority })}>{PRIORITIES.map((p) => <option key={p}>{p}</option>)}</select></td>
                    <td className="px-2 py-1"><Button type="button" size="sm" variant="ghost" aria-label={`Bỏ dòng ${g.sku} ${g.color}`} disabled={frozen || SIZES.some((s) => (g.cells[s]?.received ?? 0) > 0)} onClick={() => setGroups((gs) => gs.filter((x) => x.key !== g.key))}><Trash2 className="h-4 w-4 text-rose-600" /></Button></td>
                  </tr>
                )
              })}
            </tbody>
            <tfoot><tr className="border-t border-ink-100 font-semibold"><td className="px-2 py-2" colSpan={4}>TỔNG CỘNG</td>{SIZES.map((s) => <td key={s} className={`size-${s} size-cell num px-2 py-2 text-[16px]${total(s) > 0 ? ' has-quantity' : ''}`}>{fmtNum(total(s))}</td>)}<td className="num px-2 py-2">{fmtNum(total())}</td><td colSpan={2} /></tr></tfoot>
          </table>
        </div>
        {!!order && <p className="text-xs text-ink-500">Dòng đã có biên nhận giữ nguyên mã–màu–size; không giảm số đặt dưới số đã nhận và không xóa được.</p>}

        <fieldset disabled={frozen} className="rounded-lg border border-dashed border-ink-300 p-3">
          <legend className="px-1 text-sm font-semibold">Thêm sản phẩm vào lệnh</legend>
          <datalist id="po-codes">{codes.map((c) => <option key={c} value={c} />)}</datalist>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Mã sản phẩm (đã có hoặc mới)"><input list="po-codes" value={addCode} onChange={(e) => setAddCode(e.target.value)} placeholder="MIU66" maxLength={90} /></Field>
            <Field label="Màu / phối màu — mỗi màu một dòng"><textarea rows={2} value={addColors} onChange={(e) => setAddColors(e.target.value)} /></Field>
            <Field label="Ưu tiên"><select value={addPriority} onChange={(e) => setAddPriority(e.target.value as Priority)}>{PRIORITIES.map((p) => <option key={p}>{p}</option>)}</select></Field>
          </div>
          {knownColors.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{knownColors.map((c) => <Button key={c} type="button" size="sm" variant="ghost" onClick={() => setAddColors((v) => (v.split('\n').map((x) => x.trim()).includes(c) ? v : `${v.trim()}\n${c}`.trim()))}>+ {c}</Button>)}</div>}
          <div className="mt-2 flex flex-wrap items-end gap-2">
            {SIZES.map((s) => <Field key={s} label={s}><input inputMode="numeric" className={`size-${s} size-input${Number(addQty[s]) > 0 ? ' has-quantity' : ''}`} value={addQty[s]} onChange={(e) => setAddQty({ ...addQty, [s]: e.target.value })} /></Field>)}
            <Button type="button" variant="secondary" onClick={add}><Plus className="h-4 w-4" />Thêm các màu đã chọn</Button>
          </div>
          <p className="mt-2 flex flex-wrap items-center gap-2 text-[13px] text-ink-700">Mã chưa có trong danh mục?
            <Button type="button" size="sm" variant="secondary" onClick={() => setCreatingSku(true)}><Plus className="h-4 w-4" />Thêm sản phẩm mới</Button>
            <span className="text-ink-500">Tạo ngay tại đây, không phải chuyển trang; phần đã nhập vẫn còn.</span></p>
          <p className="mt-1 text-xs text-ink-500">Cũng có thể gõ thẳng mã mới vào ô “Mã sản phẩm”: mã chỉ được ghi vào danh mục khi lưu lệnh thành công (mặc định “Mở bán”, chưa nhập tồn).</p>
        </fieldset>

        <Field label="Ghi chú gửi xưởng"><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={3000} /></Field>
        {order && <Field error={problemOf(errors, 'lý do chỉnh sửa')} label="Lý do chỉnh sửa (bắt buộc)"><input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={450} /></Field>}
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <label className="flex items-center gap-2 text-ink-500"><input type="checkbox" checked={showCost} onChange={(e) => setShowCost(e.target.checked)} />Nhập đơn giá (tùy chọn)</label>
          {showCost && value > 0 && <span>Giá trị theo đơn giá đã nhập: <b className="num">{fmtVnd(value)}</b></span>}
        </div>
        <Notice tone="info">Lưu lệnh giữ đúng trạng thái đã chọn. Ứng dụng không gửi email hay tin nhắn cho xưởng.</Notice>
        {errors.length > 0 && <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><ul className="list-disc pl-5">{errors.map((e) => <li key={e}>{e}</li>)}</ul></div>}
        <ErrorBox error={save.error} />
      </form>
      {creatingSku && <AddSkuModal onClose={() => setCreatingSku(false)} onSaved={skuCreated} />}
    </>
  )
  return page ? (
    <section className="rounded-xl border border-ink-100 bg-white shadow-sm">
      <div className="p-5">{content}</div>
      <div className="sticky bottom-0 z-10 flex flex-wrap justify-end gap-2 rounded-b-xl border-t border-ink-100 bg-white/95 p-3 backdrop-blur">{footer}</div>
    </section>
  ) : (
    <Modal open wide title={dialogTitle} onClose={onClose} footer={footer}>
      {content}
    </Modal>
  )
}
