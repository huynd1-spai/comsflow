import { useMutation } from '@tanstack/react-query'
import { Plus, RefreshCw, Trash2 } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'
import { ApiError, get, post, put } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd, profitClass } from '../lib/format'
import { Badge, Button, ErrorBox, Field, Modal, Notice, problemOf } from './ui'
import {
  localToday, onlyDecimal, onlyDigits, previewTotals, toNum,
  type CostMode, type DiscountType, type OrderStatus, type ResolveCostResult, type RetailOrder,
} from './retail-model'

const MAX_LINES = 100
let uidSeq = 0
const nextUid = () => `l${++uidSeq}`

type ResolveState =
  | { state: 'idle' }
  | { state: 'loading' }
  | { state: 'ok'; changedFrom?: string }
  | { state: 'problem'; reason: string }
  | { state: 'error'; reason: string }

interface FormLine {
  uid: string
  product_code: string
  product_name: string
  variation: string
  quantity: string
  unit_price: string
  discount_type: DiscountType | ''
  discount_value: string
  cost_mode: CostMode
  unit_cost: string // '' = chưa có giá vốn
  cost_key: string
  cost_origin: string
  cost_note: string
  shirts_per_unit: string
  pants_per_unit: string
  other_per_unit: string
  resolvedKey: string // "code|variation" the cost was resolved/stored for
  r: ResolveState
}

interface FormState {
  date: string
  customer_name: string
  phone: string
  address: string
  source: string
  payment_method: string
  note: string
  discount_type: DiscountType | ''
  discount_value: string
  shipping_charged: string
  shipping_cost: string
  other_cost: string
  paid_amount: string
  lines: FormLine[]
}

const lineKey = (l: Pick<FormLine, 'product_code' | 'variation'>) => `${l.product_code.trim().toUpperCase()}|${l.variation.trim()}`

function blankLine(): FormLine {
  return {
    uid: nextUid(), product_code: '', product_name: '', variation: '', quantity: '1', unit_price: '', discount_type: '', discount_value: '',
    cost_mode: 'auto', unit_cost: '', cost_key: '', cost_origin: '', cost_note: '', shirts_per_unit: '0', pants_per_unit: '0', other_per_unit: '0',
    resolvedKey: '', r: { state: 'idle' },
  }
}

const numStr = (n: number | null | undefined) => (n == null ? '' : String(n))
const moneyStr = (n: number) => (n ? String(n) : '')

function fromOrder(o: RetailOrder | null): FormState {
  if (!o) {
    return {
      date: localToday(), customer_name: '', phone: '', address: '', source: '', payment_method: '', note: '', discount_type: '', discount_value: '',
      shipping_charged: '', shipping_cost: '', other_cost: '', paid_amount: '', lines: [blankLine()],
    }
  }
  return {
    date: o.date, customer_name: o.customer_name, phone: o.phone, address: o.address, source: o.source, payment_method: o.payment_method, note: o.note,
    discount_type: o.discount_type ?? '', discount_value: o.discount_value ? String(o.discount_value) : '',
    shipping_charged: moneyStr(o.shipping_charged), shipping_cost: moneyStr(o.shipping_cost), other_cost: moneyStr(o.other_cost), paid_amount: moneyStr(o.paid_amount),
    lines: o.lines.map((l) => {
      const f: FormLine = {
        uid: nextUid(), product_code: l.product_code, product_name: l.product_name, variation: l.variation, quantity: String(l.quantity), unit_price: String(l.unit_price),
        discount_type: l.discount_type ?? '', discount_value: l.discount_value ? String(l.discount_value) : '', cost_mode: l.cost_mode, unit_cost: numStr(l.unit_cost),
        cost_key: l.cost_key, cost_origin: l.cost_origin, cost_note: l.cost_note, shirts_per_unit: String(l.shirts_per_unit), pants_per_unit: String(l.pants_per_unit),
        other_per_unit: String(l.other_per_unit), resolvedKey: '', r: { state: 'idle' },
      }
      f.resolvedKey = lineKey(f)
      return f
    }),
  }
}

function previewInput(f: FormState) {
  return {
    lines: f.lines.map((l) => ({
      quantity: toNum(l.quantity), unit_price: toNum(l.unit_price), discount_type: l.discount_type, discount_value: toNum(l.discount_value),
      unit_cost: l.unit_cost === '' ? null : toNum(l.unit_cost), shirts_per_unit: toNum(l.shirts_per_unit), pants_per_unit: toNum(l.pants_per_unit), other_per_unit: toNum(l.other_per_unit),
    })),
    discount_type: f.discount_type, discount_value: toNum(f.discount_value), shipping_charged: toNum(f.shipping_charged), shipping_cost: toNum(f.shipping_cost),
    other_cost: toNum(f.other_cost), paid_amount: toNum(f.paid_amount),
  }
}

function clientErrors(f: FormState, target: OrderStatus): string[] {
  const errs: string[] = []
  if (!f.date) errs.push('Thiếu ngày bán.')
  const name = f.customer_name.trim()
  if (name.length < 1 || name.length > 150) errs.push('Tên khách phải từ 1 đến 150 ký tự.')
  if (f.lines.length < 1) errs.push('Đơn cần ít nhất một dòng sản phẩm.')
  f.lines.forEach((l, i) => {
    const t = `Dòng ${i + 1}`
    if (!l.product_code.trim()) errs.push(`${t}: thiếu mã sản phẩm.`)
    const q = toNum(l.quantity)
    if (!Number.isInteger(q) || q < 1 || q > 100000) errs.push(`${t}: số lượng phải là số nguyên từ 1 đến 100.000.`)
    if (l.unit_price === '') errs.push(`${t}: thiếu đơn giá bán.`)
    if (l.discount_type === 'percent' && toNum(l.discount_value) > 100) errs.push(`${t}: giảm giá % phải trong 0..100.`)
    if (l.cost_mode === 'manual' && l.unit_cost !== '' && !l.cost_note.trim()) errs.push(`${t}: giá vốn nhập tay cần ghi chú nguồn.`)
    if (target === 'completed' && l.unit_cost === '') errs.push(`${t}: thiếu giá vốn, chỉ lưu Nháp được, chưa thể Hoàn thành.`)
  })
  if (f.discount_type === 'percent' && toNum(f.discount_value) > 100) errs.push('Giảm giá toàn đơn % phải trong 0..100.')
  const p = previewTotals(previewInput(f))
  if (toNum(f.paid_amount) > p.revenue) errs.push('Tiền đã trả không được vượt tổng phải thanh toán.')
  return errs
}

function toPayload(f: FormState, status: OrderStatus, version: number | null) {
  return {
    date: f.date, status, customer_name: f.customer_name.trim(), phone: f.phone.trim(), address: f.address.trim(), source: f.source.trim(),
    payment_method: f.payment_method.trim(), note: f.note.trim(),
    discount_type: f.discount_type || null, discount_value: toNum(f.discount_value),
    shipping_charged: toNum(f.shipping_charged), shipping_cost: toNum(f.shipping_cost), other_cost: toNum(f.other_cost), paid_amount: toNum(f.paid_amount),
    lines: f.lines.map((l) => ({
      product_code: l.product_code.trim(), product_name: l.product_name.trim(), variation: l.variation.trim(), quantity: toNum(l.quantity), unit_price: toNum(l.unit_price),
      discount_type: l.discount_type || null, discount_value: toNum(l.discount_value), cost_mode: l.cost_mode,
      unit_cost: l.unit_cost === '' ? null : toNum(l.unit_cost), cost_key: l.cost_key, cost_origin: l.cost_mode === 'manual' ? 'manual' : l.cost_origin,
      cost_note: l.cost_mode === 'manual' ? l.cost_note.trim() : '', shirts_per_unit: toNum(l.shirts_per_unit), pants_per_unit: toNum(l.pants_per_unit),
      other_per_unit: toNum(l.other_per_unit),
    })),
    ...(version != null ? { version } : {}),
  }
}

function countsText(l: Pick<FormLine, 'shirts_per_unit' | 'pants_per_unit' | 'other_per_unit'>): string {
  const parts: string[] = []
  if (toNum(l.shirts_per_unit)) parts.push(`${l.shirts_per_unit} áo`)
  if (toNum(l.pants_per_unit)) parts.push(`${l.pants_per_unit} quần`)
  if (toNum(l.other_per_unit)) parts.push(`${l.other_per_unit} món khác`)
  return parts.join(' + ')
}

// ---------------------------------------------------------------- component

export function RetailOrderForm({ order, periodFrom, periodTo, onClose, onSaved }:
  { order: RetailOrder | null; periodFrom: string; periodTo: string; onClose: () => void; onSaved: (o: RetailOrder) => void }) {
  const [base, setBase] = useState<RetailOrder | null>(order)
  const [form, setForm] = useState<FormState>(() => fromOrder(order))
  const [problems, setProblems] = useState<string[]>([])
  const [conflict, setConflict] = useState(false)
  const [reloading, setReloading] = useState(false)
  const [reloadError, setReloadError] = useState<unknown>(null)
  const listId = useId()

  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setForm((f) => ({ ...f, [k]: v }))
  const setLine = (uid: string, patch: Partial<FormLine>) => setForm((f) => ({ ...f, lines: f.lines.map((l) => (l.uid === uid ? { ...l, ...patch } : l)) }))

  const preview = previewTotals(previewInput(form))
  const editing = base != null
  const outside = !!form.date && (form.date < periodFrom || form.date > periodTo)

  const save = useMutation({
    mutationFn: (status: OrderStatus) => (base
      ? put<RetailOrder>(`/retail/orders/${base.id}`, toPayload(form, status, base.version))
      : post<RetailOrder>('/retail/orders', toPayload(form, status, null))),
    onSuccess: (saved) => onSaved(saved),
    onError: (e) => { if (e instanceof ApiError && e.status === 409 && base) setConflict(true) },
  })

  function submit(status: OrderStatus) {
    const errs = clientErrors(form, status)
    setProblems(errs)
    setConflict(false)
    if (errs.length) return
    save.mutate(status)
  }

  async function reloadOrder() {
    if (!base) return
    setReloading(true)
    setReloadError(null)
    try {
      const fresh = await get<RetailOrder>(`/retail/orders/${base.id}`)
      setBase(fresh)
      setForm(fromOrder(fresh))
      setConflict(false)
      setProblems([])
      save.reset()
    } catch (e) { setReloadError(e) } finally { setReloading(false) }
  }

  async function resolveLine(l: FormLine, explicit: boolean) {
    const key = lineKey(l)
    if (!l.product_code.trim()) return
    setLine(l.uid, { r: { state: 'loading' } })
    try {
      const res = await post<ResolveCostResult>('/retail/resolve-cost', { product_code: l.product_code.trim(), variation: l.variation.trim(), quantity: 1 })
      setForm((f) => ({
        ...f,
        lines: f.lines.map((x) => {
          if (x.uid !== l.uid || lineKey(x) !== key) return x
          if (res.status === 'ok' && res.unit_cost != null) {
            const changed = explicit && x.unit_cost !== '' && Number(x.unit_cost) !== res.unit_cost ? fmtNum(Number(x.unit_cost)) : undefined
            return {
              ...x, unit_cost: String(res.unit_cost), cost_key: res.cost_key ?? '', cost_origin: res.cost_origin ?? '',
              shirts_per_unit: String(res.shirts_per_unit ?? 0), pants_per_unit: String(res.pants_per_unit ?? 0), other_per_unit: String(res.other_per_unit ?? 0),
              resolvedKey: key, r: { state: 'ok', changedFrom: changed },
            }
          }
          const reason = res.reason || 'Chưa xác định được giá vốn.'
          // an explicit refresh never wipes a stored price; an automatic lookup for a changed product code does
          if (explicit) return { ...x, r: { state: 'problem', reason } }
          return { ...x, unit_cost: '', cost_key: '', cost_origin: '', shirts_per_unit: '0', pants_per_unit: '0', other_per_unit: '0', resolvedKey: key, r: { state: 'problem', reason } }
        }),
      }))
    } catch (e) {
      setLine(l.uid, { r: { state: 'error', reason: e instanceof Error ? e.message : 'Không tra được giá vốn.' } })
    }
  }

  function onCodeBlur(l: FormLine) {
    if (l.cost_mode === 'auto' && l.product_code.trim() && lineKey(l) !== l.resolvedKey) void resolveLine(l, false)
  }

  function switchMode(l: FormLine, mode: CostMode) {
    if (mode === l.cost_mode) return
    setLine(l.uid, { cost_mode: mode, r: { state: 'idle' } })
    if (mode === 'auto' && l.product_code.trim()) void resolveLine({ ...l, cost_mode: 'auto' }, true)
  }

  const title = editing ? `Sửa đơn ${base.number}` : 'Tạo đơn bán lẻ'
  const isCompleted = editing && base.status === 'completed'

  return (
    <Modal
      open wide title={title} onClose={onClose}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Đóng</Button>
          <Button variant="secondary" loading={save.isPending && save.variables === 'draft'} disabled={save.isPending} onClick={() => submit('draft')}>
            {isCompleted ? 'Chuyển về Nháp' : 'Lưu nháp'}
          </Button>
          <Button loading={save.isPending && save.variables === 'completed'} disabled={save.isPending} onClick={() => submit('completed')}>
            {isCompleted ? 'Lưu thay đổi' : 'Hoàn thành đơn'}
          </Button>
        </>
      )}
    >
      <div className="space-y-5">
        {conflict && (
          <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
            <p className="font-medium">Đơn đã thay đổi ở nơi khác.</p>
            <p className="mt-1">Có người (hoặc thiết bị khác) đã lưu đơn này sau khi bạn mở. Để không ghi đè nhầm, hãy tải lại bản mới nhất; các chỉnh sửa chưa lưu trong form sẽ mất.</p>
            <Button className="mt-2" size="sm" variant="danger" loading={reloading} onClick={() => void reloadOrder()}>Tải lại đơn</Button>
            <ErrorBox error={reloadError} />
          </div>
        )}
        {!conflict && <ErrorBox error={save.error} />}
        {problems.length > 0 && (
          <Notice tone="danger">
            <p className="font-medium">Chưa lưu được, vui lòng kiểm tra:</p>
            <ul className="mt-1 list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </Notice>
        )}
        {outside && (
          <Notice tone="warning">
            Ngày bán {fmtDate(form.date)} nằm ngoài kỳ đang chọn ({fmtDate(periodFrom)} – {fmtDate(periodTo)}). Đơn vẫn được lưu, nhưng sẽ không hiện trong danh sách và KPI của kỳ này.
          </Notice>
        )}

        <section aria-label="Thông tin đơn" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Field error={problemOf(problems, 'ngày bán')} label="Ngày bán *"><input type="date" value={form.date} onChange={(e) => set('date', e.target.value)} required /></Field>
          <Field error={problemOf(problems, 'Tên khách phải')} label="Tên khách *"><input value={form.customer_name} maxLength={150} onChange={(e) => set('customer_name', e.target.value)} required autoComplete="off" /></Field>
          <Field label="Số điện thoại" hint="Giữ nguyên số 0 đầu.">
            <input type="tel" inputMode="tel" value={form.phone} maxLength={30} onChange={(e) => set('phone', e.target.value.replace(/[^\d+\s.-]/g, ''))} autoComplete="off" />
          </Field>
          <Field label="Địa chỉ" className="sm:col-span-2"><input value={form.address} onChange={(e) => set('address', e.target.value)} autoComplete="off" /></Field>
          <Field label="Nguồn đơn">
            <input list={`${listId}-src`} value={form.source} onChange={(e) => set('source', e.target.value)} placeholder="Facebook, Zalo, cửa hàng…" />
            <datalist id={`${listId}-src`}>{['Facebook', 'Zalo', 'Cửa hàng', 'Điện thoại', 'Website', 'Khác'].map((s) => <option key={s} value={s} />)}</datalist>
          </Field>
          <Field label="Hình thức thanh toán">
            <input list={`${listId}-pay`} value={form.payment_method} onChange={(e) => set('payment_method', e.target.value)} placeholder="Tiền mặt, chuyển khoản, COD…" />
            <datalist id={`${listId}-pay`}>{['Tiền mặt', 'Chuyển khoản', 'COD', 'Thẻ'].map((s) => <option key={s} value={s} />)}</datalist>
          </Field>
          <Field label="Ghi chú" className="sm:col-span-2 lg:col-span-1"><input value={form.note} onChange={(e) => set('note', e.target.value)} /></Field>
        </section>

        <section aria-label="Dòng sản phẩm" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-ink-800">Sản phẩm ({form.lines.length}/{MAX_LINES})</h4>
            <Button size="sm" variant="secondary" disabled={form.lines.length >= MAX_LINES} onClick={() => setForm((f) => ({ ...f, lines: [...f.lines, blankLine()] }))}>
              <Plus className="h-4 w-4" />Thêm dòng
            </Button>
          </div>
          {form.lines.map((l, i) => {
            const calc = preview.lines[i]
            const manual = l.cost_mode === 'manual'
            return (
              <fieldset key={l.uid} className="min-w-0 rounded-lg border border-ink-100 p-3">
                <legend className="px-1 text-xs font-semibold text-ink-700">Dòng {i + 1}</legend>
                <div className="grid gap-3 sm:grid-cols-4">
                  <Field error={problemOf(problems, `Dòng ${i + 1}: thiếu mã sản phẩm`)} label="Mã sản phẩm *"><input value={l.product_code} onChange={(e) => setLine(l.uid, { product_code: e.target.value })} onBlur={() => onCodeBlur(l)} placeholder="VD: MIU25" autoComplete="off" /></Field>
                  <Field label="Tên sản phẩm" className="sm:col-span-3"><input value={l.product_name} onChange={(e) => setLine(l.uid, { product_name: e.target.value })} /></Field>
                  <Field label="Phân loại / SKU" hint="Dùng để khớp giá vốn (VD: Set bộ, Lẻ quần, 2 Áo Dài tay)." className="sm:col-span-4">
                    <input value={l.variation} onChange={(e) => setLine(l.uid, { variation: e.target.value })} onBlur={() => onCodeBlur(l)} autoComplete="off" />
                  </Field>
                  <Field error={problemOf(problems, `Dòng ${i + 1}: số lượng`)} label="Số lượng *"><input inputMode="numeric" value={l.quantity} onChange={(e) => setLine(l.uid, { quantity: onlyDigits(e.target.value) })} /></Field>
                  <Field error={problemOf(problems, `Dòng ${i + 1}: thiếu đơn giá`)} label="Đơn giá bán (₫) *"><input inputMode="numeric" value={l.unit_price} onChange={(e) => setLine(l.uid, { unit_price: onlyDigits(e.target.value) })} /></Field>
                  <Field label="Giảm giá dòng">
                    <select value={l.discount_type} onChange={(e) => setLine(l.uid, { discount_type: e.target.value as DiscountType | '' })}>
                      <option value="">Không giảm</option><option value="amount">Giảm số tiền (₫)</option><option value="percent">Giảm theo %</option>
                    </select>
                  </Field>
                  <Field error={problemOf(problems, `Dòng ${i + 1}: giảm giá`)} label={l.discount_type === 'percent' ? 'Mức giảm (%)' : 'Mức giảm (₫)'}>
                    <input inputMode="decimal" value={l.discount_value} disabled={!l.discount_type} onChange={(e) => setLine(l.uid, { discount_value: l.discount_type === 'percent' ? onlyDecimal(e.target.value) : onlyDigits(e.target.value) })} />
                  </Field>
                </div>

                <div className="mt-3 rounded-lg bg-ink-50 p-3">
                  <div role="radiogroup" aria-label={`Cách lấy giá vốn dòng ${i + 1}`} className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                    <label className="inline-flex items-center gap-1.5"><input type="radio" name={`${l.uid}-mode`} checked={!manual} onChange={() => switchMode(l, 'auto')} />Tự động theo bảng giá</label>
                    <label className="inline-flex items-center gap-1.5"><input type="radio" name={`${l.uid}-mode`} checked={manual} onChange={() => switchMode(l, 'manual')} />Nhập tay (cần ghi nguồn)</label>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Field
                      label="Giá vốn của CẢ MỘT ĐƠN VỊ BÁN (cả set / combo), không phải giá một cái áo (₫)"
                      hint="Dòng bán 2 set → giá vốn dòng = 2 × số này. Giá được lưu cố định trong đơn; sửa bảng giá không làm đổi đơn cũ."
                    >
                      {manual
                        ? <input inputMode="numeric" value={l.unit_cost} onChange={(e) => setLine(l.uid, { unit_cost: onlyDigits(e.target.value) })} />
                        : <input readOnly aria-readonly="true" className="bg-ink-50" value={l.unit_cost === '' ? '' : fmtNum(Number(l.unit_cost))} placeholder="Nhập mã sản phẩm rồi rời ô để tra giá" />}
                    </Field>
                    {manual
                      ? <Field error={problemOf(problems, `Dòng ${i + 1}: giá vốn nhập tay`)} label="Nguồn giá vốn nhập tay *" hint="Bắt buộc, VD: báo giá xưởng 12/11."><input value={l.cost_note} onChange={(e) => setLine(l.uid, { cost_note: e.target.value })} /></Field>
                      : (
                        <div className="text-sm">
                          <div className="mb-1 text-xs font-medium text-ink-500">Kết quả tra giá</div>
                          <CostStatus line={l} />
                          <Button className="mt-2" size="sm" variant="secondary" disabled={!l.product_code.trim() || l.r.state === 'loading'} onClick={() => void resolveLine(l, true)}>
                            <RefreshCw className={`h-3.5 w-3.5 ${l.r.state === 'loading' ? 'animate-spin' : ''}`} />Lấy lại giá hiện tại
                          </Button>
                        </div>
                      )}
                  </div>
                  {manual && (
                    <div className="mt-3 grid grid-cols-3 gap-3">
                      <Field label="Áo / đơn vị bán"><input inputMode="numeric" value={l.shirts_per_unit} onChange={(e) => setLine(l.uid, { shirts_per_unit: onlyDigits(e.target.value) })} /></Field>
                      <Field label="Quần / đơn vị bán"><input inputMode="numeric" value={l.pants_per_unit} onChange={(e) => setLine(l.uid, { pants_per_unit: onlyDigits(e.target.value) })} /></Field>
                      <Field label="Món khác / đơn vị"><input inputMode="numeric" value={l.other_per_unit} onChange={(e) => setLine(l.uid, { other_per_unit: onlyDigits(e.target.value) })} /></Field>
                    </div>
                  )}
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm">
                  <div className="num text-ink-700">
                    Thành tiền sau giảm: <strong>{fmtVnd(calc.net)}</strong>
                    {calc.discount > 0 && <span className="text-ink-500"> (đã giảm {fmtNum(calc.discount)})</span>}
                    {' · '}Giá vốn dòng: <strong>{calc.cogs == null ? 'thiếu' : fmtVnd(calc.cogs)}</strong>
                  </div>
                  <Button size="sm" variant="ghost" disabled={form.lines.length <= 1} aria-label={`Xóa dòng ${i + 1}`} onClick={() => setForm((f) => ({ ...f, lines: f.lines.filter((x) => x.uid !== l.uid) }))}>
                    <Trash2 className="h-4 w-4" />Xóa dòng
                  </Button>
                </div>
              </fieldset>
            )
          })}
        </section>

        <div className="grid gap-5 lg:grid-cols-2">
          <section aria-label="Giảm giá, vận chuyển và thanh toán" className="grid gap-3 sm:grid-cols-2">
            <Field label="Giảm giá toàn đơn">
              <select value={form.discount_type} onChange={(e) => set('discount_type', e.target.value as DiscountType | '')}>
                <option value="">Không giảm</option><option value="amount">Giảm số tiền (₫)</option><option value="percent">Giảm theo %</option>
              </select>
            </Field>
            <Field error={problemOf(problems, 'Giảm giá toàn đơn')} label={form.discount_type === 'percent' ? 'Mức giảm (%)' : 'Mức giảm (₫)'}>
              <input inputMode="decimal" value={form.discount_value} disabled={!form.discount_type} onChange={(e) => set('discount_value', form.discount_type === 'percent' ? onlyDecimal(e.target.value) : onlyDigits(e.target.value))} />
            </Field>
            <Field label="Phí vận chuyển thu khách (₫)" hint="Cộng vào doanh thu đơn."><input inputMode="numeric" value={form.shipping_charged} onChange={(e) => set('shipping_charged', onlyDigits(e.target.value))} /></Field>
            <Field label="Chi phí vận chuyển thực tế (₫)" hint="Tiền ship mình trả cho đơn vị vận chuyển."><input inputMode="numeric" value={form.shipping_cost} onChange={(e) => set('shipping_cost', onlyDigits(e.target.value))} /></Field>
            <Field label="Chi phí khác (₫)" hint="Đóng gói, phí thanh toán…"><input inputMode="numeric" value={form.other_cost} onChange={(e) => set('other_cost', onlyDigits(e.target.value))} /></Field>
            <Field error={problemOf(problems, 'Tiền đã trả')} label="Khách đã trả (₫)"><input inputMode="numeric" value={form.paid_amount} onChange={(e) => set('paid_amount', onlyDigits(e.target.value))} /></Field>
          </section>

          <section aria-label="Tổng hợp tạm tính" className="rounded-lg border border-ink-100 bg-ink-50 p-3">
            <h4 className="mb-2 text-sm font-semibold text-ink-800">Tạm tính (xem trước)</h4>
            <dl className="num space-y-1 text-sm">
              <Row label="Tiền hàng gốc" value={fmtVnd(preview.gross)} />
              <Row label="Giảm theo dòng" value={`− ${fmtVnd(preview.lineDiscount)}`} />
              <Row label="Giảm toàn đơn" value={`− ${fmtVnd(preview.orderDiscount)}`} />
              <Row label="Doanh thu hàng" value={fmtVnd(preview.goods)} />
              <Row label="Phí vận chuyển thu khách" value={`+ ${fmtVnd(preview.shippingCharged)}`} />
              <Row label="Doanh thu đơn" value={fmtVnd(preview.revenue)} strong />
              <Row label={preview.missingCost ? 'Giá vốn (còn dòng thiếu)' : 'Giá vốn'} value={`− ${fmtVnd(preview.cogs)}`} warn={preview.missingCost} />
              <Row label="Chi trực tiếp khác" value={`− ${fmtVnd(preview.directOther)}`} />
              <Row label="Lợi nhuận trước phân bổ" value={fmtVnd(preview.profit)} strong cls={profitClass(preview.profit)} />
              <Row label="Còn phải trả" value={fmtVnd(preview.remaining)} />
              <Row label="Tổng món" value={`${fmtNum(preview.shirts)} áo · ${fmtNum(preview.pants)} quần${preview.other ? ` · ${fmtNum(preview.other)} khác` : ''}`} />
            </dl>
            <p className="mt-2 text-xs text-ink-500">Chỉ là bản xem trước trên trình duyệt. Sau khi lưu, số liệu chính thức do máy chủ tính. Chỉ đơn Hoàn thành mới vào P&L.</p>
            {preview.missingCost && <p className="mt-1 text-xs text-amber-800">Còn dòng thiếu giá vốn: lưu Nháp được, nhưng chưa thể Hoàn thành.</p>}
          </section>
        </div>
      </div>
    </Modal>
  )
}

function Row({ label, value, strong, warn, cls }: { label: string; value: ReactNode; strong?: boolean; warn?: boolean; cls?: string }) {
  return (
    <div className={`flex justify-between gap-3 ${strong ? 'border-t border-ink-100 pt-1 font-semibold' : ''} ${warn ? 'text-amber-800' : ''}`}>
      <dt className="text-ink-700">{label}</dt><dd className={`text-right ${cls ?? ''}`}>{value}</dd>
    </div>
  )
}

function CostStatus({ line: l }: { line: FormLine }) {
  const counts = countsText(l)
  const origin = l.cost_origin === 'structure' ? 'cấu trúc phân loại' : l.cost_origin === 'unit-cost' ? 'bảng giá đơn' : l.cost_origin
  return (
    <div className="space-y-1" aria-live="polite">
      {l.r.state === 'loading' && <span className="text-ink-500">Đang tra giá vốn…</span>}
      {l.r.state === 'problem' && <Notice tone="warning">{l.r.reason} {l.unit_cost !== '' ? 'Giữ nguyên giá vốn đã lưu.' : 'Đơn Nháp vẫn lưu được; hãy bổ sung bảng giá hoặc chuyển sang nhập tay để Hoàn thành.'}</Notice>}
      {l.r.state === 'error' && <Notice tone="danger">{l.r.reason}</Notice>}
      {l.r.state === 'ok' && l.r.changedFrom && <Notice tone="info">Giá vốn đã đổi từ {l.r.changedFrom} ₫ (đã lưu) sang {fmtNum(Number(l.unit_cost))} ₫ (giá hiện tại). Nhớ lưu đơn để áp dụng.</Notice>}
      {l.unit_cost !== '' && l.r.state !== 'loading' && (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone="green">{fmtVnd(Number(l.unit_cost))} / đơn vị bán</Badge>
          {counts && <Badge tone="gray">{counts}</Badge>}
          {origin && <Badge tone="blue">{origin}{l.cost_key ? `: ${l.cost_key}` : ''}</Badge>}
        </div>
      )}
      {l.unit_cost === '' && l.r.state === 'idle' && <span className="text-ink-500">Chưa có giá vốn. Nhập mã sản phẩm / phân loại rồi rời ô để tra.</span>}
    </div>
  )
}
