// Order editor: one row per code + colour, S/M/L/XL columns. New codes/colours can be typed right here;
// the new SKUs are only saved together with the order.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { ApiError, get, post, put } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import {
  GOODS_TYPES, PRIORITIES, SIZES, STATUSES, type ForecastTable, type Order, type Priority, type QuickLine, type Size,
} from './production-model'
import { dropOrderDraft, type OrderDraft } from './production-order-draft'
import { ProductThumb, useLookups } from './production-parts'
import { useCapabilities } from './production-quality-parts'
import { AddSkuModal } from './production-add-sku'
import { Button, ErrorBox, Field, Modal, Notice, problemOf, Select, toast, toOptions, useConfirm } from './ui'
import { MissingStandards, type LineRef } from './production-missing-standards'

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
  const [advanced, setAdvanced] = useState(false)
  const [ask, askDialog] = useConfirm()
  const can = useCapabilities()
  // a new order can be kept as a draft or, by someone who may approve, made official in the same step
  const canOfficial = !order && can('order_approve')

  const requester = requestedBy || (order ? '' : lk.data?.user_name ?? '')
  const frozen = !!order?.cancelled && !reopen
  // a new order is always a draft; only the confirmation gate moves it on (older orders keep their free statuses)
  const statusLocked = !order || (!order.confirmation && (order.status === 'Nháp' || !order.legacy))
  const codes = [...new Set(catalogue.map((v) => v.product_code))]
  const knownColors = [...new Set(catalogue.filter((v) => v.product_code === addCode.trim().toUpperCase()).map((v) => v.color))]
  const find = (sku: string, color: string, size: Size) => catalogue.find((v) => v.product_code === sku.toUpperCase() && v.color.toLowerCase() === color.toLowerCase() && v.size === size)

  // products of the catalogue not yet in the order, for the one-step picker
  const pickable = [...new Map(catalogue.map((v) => [groupKey(v.product_code, v.color), v])).entries()].filter(([k]) => !groups.some((g) => g.key === k))
  const needOf = (sku: string, color: string) => SIZES.reduce((n, s) => n + (find(sku, color, s)?.forecast.need ?? 0), 0)
  /** Adds one code · colour; a new order starts from the suggested quantities, which can be changed. */
  function addExisting(key: string) {
    const item = pickable.find(([k]) => k === key)?.[1]
    if (!item) return
    const cells: Group['cells'] = {}
    let priority: Priority = 'THƯỜNG'
    for (const size of SIZES) {
      const v = find(item.product_code, item.color, size)
      if (!v) continue
      cells[size] = { ...blankCell(), variantId: v.id, qty: !order && v.forecast.need > 0 ? String(v.forecast.need) : '' }
      priority = highest(priority, v.priority)
    }
    setGroups((gs) => [...gs, { key, sku: item.product_code, color: item.color, priority, goods: item.goods_type ?? '', cells }])
  }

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
    mutationFn: async (official: boolean) => {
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
      if (order) return { order: await put<Order>(`/production/orders/${order.id}`, { version: order.version, reason, reopen, order: body }), official, failed: '' }
      const saved = await post<Order>('/production/orders', body)
      if (!official) return { order: saved, official, failed: '' }
      try {
        const done = await post<Order>(`/production/orders/${saved.id}/confirm`, { version: saved.version, reason: '', status: 'Đã xác nhận', allow_missing: true })
        return { order: done, official, failed: '' }
      } catch (e) {
        // the order exists as a draft now: close the form so a second try cannot create it twice
        return { order: saved, official, failed: e instanceof Error ? e.message : 'lỗi không rõ' }
      }
    },
    onSuccess: ({ order: o, official, failed }) => {
      dropOrderDraft()
      void qc.invalidateQueries({ queryKey: ['production'] })
      if (failed) toast.error(`Đã lưu nháp ${o.code} nhưng chưa lên chính thức được: ${failed}`)
      else if (official) toast.success(`${o.code} đã lên chính thức.`)
      onSaved(o, !order)
    },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })

  /** The new product is created in a dialog on top of this form (nothing typed here is lost) and then fills the add panel. */
  const [creatingSku, setCreatingSku] = useState(false)
  const skuCreated = (_msg: string, made?: { code: string; colors: string[] }) => {
    setCreatingSku(false)
    if (made) { setAddCode(made.code); setAddColors(made.colors.join('\n')) }
    toast.success('Đã tạo sản phẩm. Nhập số lượng theo size rồi bấm “Thêm các màu đã chọn”.')
  }

  function validate() {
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
    return !errs.length
  }

  function submit(ev: React.FormEvent) {
    ev.preventDefault()
    if (validate()) save.mutate(false)
  }

  /** Looks up which lines have no locked sample, then asks the person to confirm with that in front of them. */
  const check = useMutation({
    mutationFn: () => post<{ lines: LineRef[] }>('/production/orders/standards-check', {
      lines: groups.flatMap((g) => SIZES.filter((s) => Number(g.cells[s]?.qty) > 0).map((s) => ({ sku: g.sku, color: g.color, size: s }))),
    }),
    onSuccess: ({ lines }) => ask({
      title: 'Lên lệnh chính thức?', confirmLabel: 'Lên chính thức',
      body: <div className="space-y-2">
        <p>Bạn chắc chắn đã kiểm tra kỹ và muốn tạo lệnh sản xuất này?</p>
        <p>Xưởng <b>{supplier.trim()}</b> · <b>{fmtNum(total())} sp</b> · hẹn giao <b>{delivery ? fmtDate(delivery) : 'chưa hẹn'}</b></p>
        <MissingStandards lines={lines} />
      </div>,
      onConfirm: () => save.mutate(true),
    }),
  })

  const dialogTitle = order ? `Chỉnh sửa ${order.code}` : 'Lập lệnh sản xuất'
  const footer = <><Button variant="secondary" onClick={onClose}>Đóng, không lưu</Button><Button type="submit" form="po-form" variant={canOfficial ? 'secondary' : 'primary'} loading={save.isPending && !save.variables} disabled={save.isPending || check.isPending}>{order ? 'Lưu chỉnh sửa và nhật ký' : 'Lưu nháp'}</Button>
    {canOfficial && <Button type="button" loading={check.isPending || (save.isPending && save.variables)} disabled={save.isPending} onClick={() => { if (validate()) check.mutate() }}>Lên chính thức</Button>}</>
  const errorList = errors.length > 0 && <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><ul className="list-disc pl-5">{errors.map((e) => <li key={e}>{e}</li>)}</ul></div>
  const qtyClass = (filled: boolean) => `num !h-12 !px-1 text-center !text-lg font-bold ${filled ? '!border-brand-200 !bg-brand-50' : ''}`
  const card = 'rounded-xl border border-ink-100 bg-white'
  const heading = 'border-b border-ink-100 px-4 py-3 text-[15.5px] font-semibold sm:px-5'
  const content = (
    <>
      <form id="po-form" onSubmit={submit} className="space-y-4" noValidate>
        <section className={card} aria-label="Xưởng và thời hạn">
          <h2 className={heading}>Xưởng và thời hạn</h2>
          <div className="grid gap-3 p-4 sm:grid-cols-2 sm:p-5 xl:grid-cols-3">
            <Field error={problemOf(errors, 'Nhập nhà xưởng')} label="Nhà xưởng" hint="Gõ tên mới sẽ tạo đối tác loại NCC khi lưu.">
              <Select block search label="Nhà xưởng" placeholder="Chọn hoặc gõ tên xưởng" invalid={!!problemOf(errors, 'Nhập nhà xưởng')} value={supplier} onChange={(v) => setSupplier(v.slice(0, 200))}
                create={(t) => `Dùng “${t}” (xưởng mới)`} options={toOptions(lk.data?.suppliers.map((x) => x.name))} />
            </Field>
            <Field label="Ngày yêu cầu giao"><input type="date" value={delivery} onChange={(e) => setDelivery(e.target.value)} /></Field>
            <Field error={problemOf(errors, 'người đặt lệnh')} label="Người đặt lệnh"><input value={requester} onChange={(e) => setRequestedBy(e.target.value)} maxLength={200} /></Field>
            <Field error={problemOf(errors, 'ngày giờ lập lệnh')} label="Ngày giờ lập lệnh (giờ Việt Nam)"><input type="datetime-local" value={orderedAt} onChange={(e) => setOrderedAt(e.target.value)} /></Field>
            <Field label="Mã lệnh (để trống để sinh tự động)"><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="LSX-YYYYMMDD-01" maxLength={90} /></Field>
            <Field label="Trạng thái nội bộ" hint={statusLocked ? (canOfficial ? 'Bấm "Lên chính thức" để đưa vào sản xuất, hoặc "Lưu nháp" để xem lại sau.' : 'Lệnh còn nháp; người có quyền duyệt đưa vào sản xuất bằng "Lên chính thức".') : undefined}>
              <select value={status} disabled={statusLocked} onChange={(e) => setStatus(e.target.value)}>{STATUSES.filter((s) => !order?.confirmation || s !== 'Nháp').map((s) => <option key={s}>{s}</option>)}</select></Field>
          </div>
          {order?.cancelled && <div className="px-4 pb-4 sm:px-5"><Notice tone="warning"><label className="flex items-center gap-2"><input type="checkbox" checked={reopen} onChange={(e) => setReopen(e.target.checked)} />Khôi phục phần chưa nhận trước khi sửa số lượng</label></Notice></div>}
        </section>

        <section className={card} aria-label="Sản phẩm">
          <h2 className={heading}>Sản phẩm</h2>
          {groups.length === 0 && <p className="border-b border-ink-100 px-4 py-4 text-sm text-ink-500 sm:px-5">Lệnh chưa có sản phẩm. Chọn sản phẩm ở ô bên dưới, hoặc thêm mã mới.</p>}
          <ul className="divide-y divide-ink-100">
            {groups.map((g) => {
              const sample = catalogue.find((v) => v.product_code === g.sku && v.color.toLowerCase() === g.color.toLowerCase())
              return (
                <li key={g.key} className="space-y-3 px-4 py-4 sm:px-5">
                  <div className="flex items-center gap-3">
                    <ProductThumb url={sample?.photo_url} source={sample?.photo_source} label={`${g.sku} ${g.color}`} />
                    <div className="mr-auto min-w-0 flex-1"><b className="block text-[15px]">{g.sku} · {g.color}</b><span className="block max-w-64 truncate text-[13px] text-ink-500">{sample?.name ?? 'Mã mới, ghi vào danh mục khi lưu lệnh'}</span></div>
                    <b className="shrink-0 whitespace-nowrap text-base">{fmtNum(SIZES.reduce((n, s) => n + (Number(g.cells[s]?.qty) || 0), 0))} sp</b>
                    <Button type="button" size="sm" variant="ghost" aria-label={`Bỏ dòng ${g.sku} ${g.color}`} disabled={frozen || SIZES.some((s) => (g.cells[s]?.received ?? 0) > 0)} onClick={() => setGroups((gs) => gs.filter((x) => x.key !== g.key))}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Select disabled={frozen} prefix="Loại hàng" label={`Loại hàng ${g.sku} ${g.color}`} value={g.goods} onChange={(v) => patchGroup(g.key, { goods: v })}
                      options={[{ value: '', label: 'Chưa chọn' }, ...(g.goods === '__mixed__' ? [{ value: '__mixed__', label: 'Khác nhau theo size' }] : []), ...toOptions(GOODS_TYPES)]} />
                    <Select disabled={frozen} prefix="Ưu tiên" label={`Ưu tiên ${g.sku} ${g.color}`} value={g.priority} onChange={(v) => patchGroup(g.key, { priority: v as Priority })} options={toOptions(PRIORITIES)} />
                  </div>
                  <div className="grid max-w-xl grid-cols-4 gap-2 sm:gap-2.5">
                    {SIZES.map((s) => {
                      const cell = g.cells[s]
                      const problem = problemOf(errors, `${g.sku} ${g.color} ${s}:`)
                      const suggested = order ? 0 : find(g.sku, g.color, s)?.forecast.need ?? 0
                      return (
                        <div key={s} className="min-w-0 text-center">
                          <div className="mb-1 text-[13px] font-bold">{s}</div>
                          <input disabled={frozen} inputMode="numeric" className={qtyClass((Number(cell?.qty) || 0) > 0)} placeholder="0" aria-invalid={problem ? true : undefined} title={problem} aria-label={`${g.sku} ${g.color} ${s}`} value={cell?.qty ?? ''} onChange={(e) => setQty(g, s, e.target.value)} />
                          {problem && <div role="alert" className="mt-0.5 text-[11px] font-medium text-danger">{problem.split(': ').slice(1).join(': ')}</div>}
                          {!!cell?.received && <div className="text-[11.5px] text-ink-500">đã nhận {fmtNum(cell.received)}</div>}
                          {suggested > 0 && <div className="text-[11.5px] text-ink-500">gợi ý {fmtNum(suggested)}</div>}
                          {showCost && !!(Number(cell?.qty) || 0) && <input disabled={frozen} inputMode="numeric" className="num mt-1 !px-1 text-center text-xs" placeholder="đơn giá" aria-label={`Đơn giá ${g.sku} ${g.color} ${s}`} value={cell?.cost ?? ''}
                            onChange={(e) => patchGroup(g.key, { cells: { ...g.cells, [s]: { ...g.cells[s]!, cost: e.target.value.trim() === '' ? null : Math.max(0, Math.round(Number(e.target.value) || 0)) } } })} />}
                        </div>
                      )
                    })}
                  </div>
                </li>
              )
            })}
          </ul>
          {groups.length > 0 && (
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-ink-100 bg-subtle px-4 py-2.5 text-sm sm:px-5">
              <span className="mr-auto font-semibold">Tổng cộng {fmtNum(total())} sp</span>
              {SIZES.map((s) => <span key={s} className="text-ink-500">{s} <b className="num text-ink-900">{fmtNum(total(s))}</b></span>)}
            </div>
          )}
          {!!order && <p className="border-t border-ink-100 px-4 py-2 text-xs text-ink-500 sm:px-5">Dòng đã có biên nhận giữ nguyên mã–màu–size; không giảm số đặt dưới số đã nhận và không xóa được.</p>}

          <div className="space-y-3 border-t border-ink-100 p-4 sm:p-5">
            <Select block search disabled={frozen} label="Thêm sản phẩm có sẵn" placeholder={groups.length ? 'Thêm sản phẩm khác' : 'Chọn sản phẩm để bắt đầu'} value="" onChange={addExisting}
              options={pickable.map(([k, v]) => { const need = needOf(v.product_code, v.color); return { value: k, label: `${v.product_code} · ${v.color}`, hint: `${v.name}${need ? ` · đề xuất ${fmtNum(need)}` : ''}` } })} />
            <Button type="button" size="sm" variant="ghost" aria-expanded={advanced} onClick={() => setAdvanced(!advanced)}><Plus className="h-4 w-4" />Thêm nhiều màu hoặc mã mới</Button>
            {advanced && (
              <fieldset disabled={frozen} className="rounded-lg border border-dashed border-ink-200 p-3">
                <legend className="sr-only">Thêm nhiều màu hoặc mã mới</legend>
                <datalist id="po-codes">{codes.map((c) => <option key={c} value={c} />)}</datalist>
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field label="Mã sản phẩm (đã có hoặc mới)"><input list="po-codes" value={addCode} onChange={(e) => setAddCode(e.target.value)} placeholder="MIU66" maxLength={90} /></Field>
                  <Field label="Màu / phối màu — mỗi màu một dòng"><textarea rows={2} value={addColors} onChange={(e) => setAddColors(e.target.value)} /></Field>
                  <Field label="Ưu tiên"><select value={addPriority} onChange={(e) => setAddPriority(e.target.value as Priority)}>{PRIORITIES.map((p) => <option key={p}>{p}</option>)}</select></Field>
                </div>
                {knownColors.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{knownColors.map((c) => <Button key={c} type="button" size="sm" variant="ghost" onClick={() => setAddColors((v) => (v.split('\n').map((x) => x.trim()).includes(c) ? v : `${v.trim()}\n${c}`.trim()))}>+ {c}</Button>)}</div>}
                <div className="mt-2 grid max-w-xl grid-cols-4 gap-2">
                  {SIZES.map((s) => <Field key={s} label={s}><input inputMode="numeric" className={qtyClass(Number(addQty[s]) > 0)} value={addQty[s]} onChange={(e) => setAddQty({ ...addQty, [s]: e.target.value })} /></Field>)}
                </div>
                <Button type="button" variant="secondary" className="mt-3" onClick={add}><Plus className="h-4 w-4" />Thêm các màu đã chọn</Button>
                <p className="mt-3 flex flex-wrap items-center gap-2 text-[13px] text-ink-700">Mã chưa có trong danh mục?
                  <Button type="button" size="sm" variant="secondary" onClick={() => setCreatingSku(true)}><Plus className="h-4 w-4" />Thêm sản phẩm mới</Button>
                  <span className="text-ink-500">Tạo ngay tại đây, không phải chuyển trang; phần đã nhập vẫn còn.</span></p>
                <p className="mt-1 text-xs text-ink-500">Cũng có thể gõ thẳng mã mới vào ô “Mã sản phẩm”: mã chỉ được ghi vào danh mục khi lưu lệnh thành công (mặc định “Mở bán”, chưa nhập tồn).</p>
              </fieldset>
            )}
          </div>
        </section>

        <section className={`${card} space-y-3 p-4 sm:p-5`} aria-label="Ghi chú">
          <Field label="Ghi chú gửi xưởng"><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={3000} /></Field>
          {order && <Field error={problemOf(errors, 'lý do chỉnh sửa')} label="Lý do chỉnh sửa (bắt buộc)"><input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={450} /></Field>}
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <label className="flex items-center gap-2 text-ink-500"><input type="checkbox" checked={showCost} onChange={(e) => setShowCost(e.target.checked)} />Nhập đơn giá (tùy chọn)</label>
            {showCost && value > 0 && <span>Giá trị theo đơn giá đã nhập: <b className="num">{fmtVnd(value)}</b></span>}
          </div>
          <Notice tone="info">Lưu lệnh giữ đúng trạng thái đã chọn. Ứng dụng không gửi email hay tin nhắn cho xưởng.</Notice>
          {!page && errorList}
          <ErrorBox error={save.error ?? check.error} />
        </section>
      </form>
      {askDialog}
      {creatingSku && <AddSkuModal onClose={() => setCreatingSku(false)} onSaved={skuCreated} />}
    </>
  )
  const summary: [string, string][] = [['Xưởng', supplier.trim() || 'Chưa chọn'], ['Hẹn giao', delivery ? fmtDate(delivery) : 'Chưa hẹn'], ['Số mã màu', fmtNum(groups.length)]]
  return page ? (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0">{content}</div>
      <aside className={`${card} xl:sticky xl:top-0`} aria-label="Tóm tắt lệnh">
        <h2 className={heading}>Tóm tắt lệnh</h2>
        <div className="space-y-4 p-4 sm:p-5">
          <dl className="space-y-2.5 text-sm">
            {summary.map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-ink-500">{k}</dt><dd className="min-w-0 break-words text-right font-semibold">{v}</dd></div>)}
            <div className="flex justify-between gap-3 border-t border-ink-100 pt-3 text-[17px]"><dt className="text-ink-500">Tổng số lượng</dt><dd className="num font-bold">{fmtNum(total())} sp</dd></div>
          </dl>
          {errorList}
          <div className="flex flex-col-reverse gap-2">{footer}</div>
        </div>
      </aside>
    </div>
  ) : (
    <Modal open wide title={dialogTitle} onClose={onClose} footer={footer}>
      {content}
    </Modal>
  )
}
