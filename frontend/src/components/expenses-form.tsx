import { useMutation } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { ApiError, post, put } from '../lib/api'
import { fmtNum, fmtVnd } from '../lib/format'
import { Button, ErrorBox, Field, Modal, Notice, problemOf } from './ui'
import {
  BASIS_LABEL, blankExpense, CHANNEL_KEYS, CHANNEL_NAME, activeShareChannels, fromExpense, netAmount, shareTotal, toBody, validateExpense,
  type AllocationBasis, type ChannelKey, type Driver, type Expense, type ExpenseForm as FormState, type ExpenseKind, type ExpenseStatus,
} from './expenses-model'

const dec = (s: string) => {
  const t = s.replace(',', '.').replace(/[^0-9.]/g, '')
  const i = t.indexOf('.')
  return i < 0 ? t : t.slice(0, i + 1) + t.slice(i + 1).replace(/\./g, '')
}
const toN = (s: string) => { const n = Number(s); return s.trim() === '' || Number.isNaN(n) ? 0 : n }
const localToday = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }

export function ExpenseFormModal({ expense, defaultKind, onClose, onSaved }:
  { expense: Expense | null; defaultKind: ExpenseKind; onClose: () => void; onSaved: (e: Expense) => void }) {
  const [base, setBase] = useState<Expense | null>(expense)
  const [form, setForm] = useState<FormState>(() => (expense ? fromExpense(expense) : blankExpense(defaultKind, localToday())))
  const [problems, setProblems] = useState<string[]>([])
  const [conflict, setConflict] = useState(false)
  const listId = useId()
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setForm((f) => ({ ...f, [k]: v }))

  const editing = base != null
  const total = shareTotal(form)
  const multi = activeShareChannels(form) > 1
  const totalOk = Math.abs(total - 100) <= 0.001
  // more than one channel with a share > 0 -> only 'days' or 'once' are allowed (BR-07 / FR-EXP-02)
  const basisOptions = (Object.keys(BASIS_LABEL) as AllocationBasis[]).filter((b) => !(form.shareMode === 'shares' && multi && b !== 'days' && b !== 'once'))
  const basisValue = basisOptions.includes(form.allocation_basis) ? form.allocation_basis : 'days'

  const amountNum = toN(form.amount)
  const vatRate = toN(form.vat_rate)
  const counted = netAmount(amountNum, vatRate, form.vat_included, form.deduct_vat)

  const save = useMutation({
    mutationFn: (status: ExpenseStatus) => {
      const body = toBody({ ...form, allocation_basis: basisValue }, status, base ? base.version : null)
      return base ? put<Expense>(`/expenses/${base.id}`, body) : post<Expense>('/expenses', body)
    },
    onSuccess: (e) => onSaved(e),
    onError: (err) => { if (err instanceof ApiError && err.status === 409 && base) setConflict(true) },
  })

  function submit(status: ExpenseStatus) {
    const errs = validateExpense({ ...form, allocation_basis: basisValue })
    setProblems(errs)
    setConflict(false)
    if (!errs.length) save.mutate(status)
  }

  function reloadFromServer() {
    const cur = (save.error instanceof ApiError ? (save.error.detail as { current?: Expense } | null)?.current : undefined)
    if (!cur) return
    setBase(cur)
    setForm(fromExpense(cur))
    setConflict(false)
    setProblems([])
    save.reset()
  }

  const curStatus = base?.status ?? 'draft'

  return (
    <Modal
      open wide title={editing ? `Sửa khoản chi: ${base.name}` : form.kind === 'fixed' ? 'Thêm định phí' : 'Thêm biến phí'} onClose={onClose}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Đóng</Button>
          <Button variant="secondary" loading={save.isPending && save.variables === 'draft'} disabled={save.isPending} onClick={() => submit('draft')}>
            {curStatus === 'approved' ? 'Lưu và chuyển về Nháp' : 'Lưu nháp'}
          </Button>
          <Button loading={save.isPending && save.variables === 'approved'} disabled={save.isPending} onClick={() => submit('approved')}>
            {curStatus === 'approved' ? 'Lưu (giữ đã duyệt)' : 'Lưu và duyệt'}
          </Button>
        </>
      )}
    >
      <div className="space-y-5">
        {conflict && (
          <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
            <p className="font-medium">Khoản chi đã thay đổi ở nơi khác.</p>
            <p className="mt-1">Hãy tải lại bản mới nhất rồi chỉnh tiếp; các thay đổi chưa lưu trong form sẽ mất.</p>
            <Button className="mt-2" size="sm" variant="danger" onClick={reloadFromServer}>Tải lại khoản chi</Button>
          </div>
        )}
        {!conflict && <ErrorBox error={save.error} />}
        {problems.length > 0 && <Notice tone="danger"><p className="font-medium">Chưa lưu được:</p><ul className="mt-1 list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul></Notice>}
        <Notice tone="warning">
          Chỉ khoản chi <strong>Đã duyệt</strong> mới bị trừ vào P&L. Đừng nhập lại ADS, phí sàn, TSP hay giá vốn vì P&L gốc đã tính các khoản này.
        </Notice>

        {!editing && (
          <div role="radiogroup" aria-label="Loại chi phí" className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
            <label className="inline-flex items-center gap-1.5"><input type="radio" name="kind" checked={form.kind === 'fixed'} onChange={() => set('kind', 'fixed')} />Định phí (số tiền cố định theo kỳ)</label>
            <label className="inline-flex items-center gap-1.5"><input type="radio" name="kind" checked={form.kind === 'variable'} onChange={() => set('kind', 'variable')} />Biến phí (theo doanh thu hoặc theo đơn)</label>
          </div>
        )}

        <section className="grid gap-3 sm:grid-cols-3" aria-label="Thông tin khoản chi">
          <Field error={problemOf(problems, 'tên khoản chi')} label="Tên khoản chi *" className="sm:col-span-3"><input value={form.name} maxLength={200} onChange={(e) => set('name', e.target.value)} autoComplete="off" /></Field>
          <Field label="Nhóm chi phí">
            <input list={`${listId}-cat`} value={form.category} onChange={(e) => set('category', e.target.value)} placeholder="Nhân sự, mặt bằng…" />
            <datalist id={`${listId}-cat`}>{['Nhân sự', 'Mặt bằng', 'Marketing', 'Vận hành', 'Phần mềm', 'Khác'].map((s) => <option key={s} value={s} />)}</datalist>
          </Field>
          <Field label="Mục đích ngân sách"><input value={form.budget_purpose} onChange={(e) => set('budget_purpose', e.target.value)} /></Field>
          <Field label="Ghi chú"><input value={form.note} onChange={(e) => set('note', e.target.value)} /></Field>
        </section>

        {form.kind === 'fixed' ? (
          <section className="space-y-3" aria-label="Định phí">
            <div className="grid gap-3 sm:grid-cols-3">
              <Field error={problemOf(problems, 'ngày bắt đầu.')} label="Từ ngày *"><input type="date" value={form.period_start} onChange={(e) => set('period_start', e.target.value)} /></Field>
              <Field error={problemOf(problems, 'ngày kết thúc kỳ') ?? problemOf(problems, 'Ngày kết thúc phải')} label={basisValue === 'once' ? 'Đến ngày' : 'Đến ngày *'} hint={basisValue === 'once' ? 'Có thể bỏ trống khi ghi nhận một lần.' : 'Bắt buộc với cách chia theo ngày / GMV / đơn / áo. Một ngày: chọn trùng ngày bắt đầu.'}><input type="date" value={form.period_end} min={form.period_start} onChange={(e) => set('period_end', e.target.value)} /></Field>
              <Field error={problemOf(problems, 'Số tiền phải')} label="Số tiền (₫) *"><input inputMode="decimal" value={form.amount} onChange={(e) => set('amount', dec(e.target.value))} /></Field>
            </div>

            <fieldset className="rounded-lg border border-ink-100 p-3">
              <legend className="px-1 text-xs font-semibold text-ink-700">Chia cho kênh nào</legend>
              <div role="radiogroup" aria-label="Cách chia kênh" className="mb-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
                <label className="inline-flex items-center gap-1.5"><input type="radio" name="sharemode" checked={form.shareMode === 'shares'} onChange={() => set('shareMode', 'shares')} />Chia theo tỷ lệ % từng kênh</label>
                <label className="inline-flex items-center gap-1.5"><input type="radio" name="sharemode" checked={form.shareMode === 'legacy'} onChange={() => set('shareMode', 'legacy')} />Kiểu cũ (một kênh / tất cả)</label>
              </div>
              {form.shareMode === 'shares' ? (
                <>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {CHANNEL_KEYS.map((c) => (
                      <Field key={c} label={`${CHANNEL_NAME[c]} (%)`}>
                        <input inputMode="decimal" value={form.shares[c]} onChange={(e) => set('shares', { ...form.shares, [c]: dec(e.target.value) })} aria-describedby={`${listId}-total`} />
                      </Field>
                    ))}
                  </div>
                  <p id={`${listId}-total`} role="status" className={`num mt-2 text-sm font-medium ${totalOk ? 'text-emerald-700' : 'text-rose-700'}`}>
                    Tổng: {fmtNum(total)}% {totalOk ? '(đủ 100%)' : '(phải bằng 100%)'}
                  </p>
                </>
              ) : (
                <Field label="Kênh áp dụng" hint="'Tất cả' giữ cách chia cũ: TikTok/Shopee theo thiết lập chung, Bán lẻ không nhận phần nào.">
                  <select value={form.legacyChannel} onChange={(e) => set('legacyChannel', e.target.value as 'all' | ChannelKey)}>
                    <option value="all">Tất cả (theo thiết lập chia chung)</option>{CHANNEL_KEYS.map((c) => <option key={c} value={c}>{CHANNEL_NAME[c]}</option>)}
                  </select>
                </Field>
              )}
              <div className="mt-3 max-w-md">
                <Field
                  label="Căn cứ phân bổ trong kỳ"
                  hint={form.shareMode === 'shares' && multi ? 'Chia cho nhiều kênh chỉ được chia theo ngày hoặc một lần.' : 'GMV / số đơn / số áo: chia theo ngày có số liệu của kênh; thiếu số liệu sẽ có cảnh báo.'}
                >
                  <select value={basisValue} onChange={(e) => set('allocation_basis', e.target.value as AllocationBasis)}>
                    {basisOptions.map((b) => <option key={b} value={b}>{BASIS_LABEL[b]}</option>)}
                  </select>
                </Field>
              </div>
            </fieldset>
          </section>
        ) : (
          <section className="space-y-3" aria-label="Biến phí">
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Tính theo">
                <select value={form.driver} onChange={(e) => set('driver', e.target.value as Driver)}>
                  <option value="revenue">Phần trăm doanh thu / GMV</option><option value="order">Số tiền trên mỗi đơn</option>
                </select>
              </Field>
              {form.driver === 'revenue'
                ? <Field error={problemOf(problems, 'theo doanh thu')} label="Tỷ lệ (%) *" hint="Lớn hơn 0, tối đa 100. Tính trên GMV từng ngày (GMV âm tính 0)."><input inputMode="decimal" value={form.rate_percent} onChange={(e) => set('rate_percent', dec(e.target.value))} /></Field>
                : <Field error={problemOf(problems, 'đơn giá không âm')} label="Đơn giá mỗi đơn (₫) *"><input inputMode="decimal" value={form.unit_amount} onChange={(e) => set('unit_amount', dec(e.target.value))} /></Field>}
            </div>
            <fieldset className="rounded-lg border border-ink-100 p-3">
              <legend className="px-1 text-xs font-semibold text-ink-700">Kênh áp dụng *</legend>
              <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                {CHANNEL_KEYS.map((c) => (
                  <label key={c} className="inline-flex items-center gap-1.5"><input type="checkbox" checked={form.channels[c]} onChange={(e) => set('channels', { ...form.channels, [c]: e.target.checked })} />{CHANNEL_NAME[c]}</label>
                ))}
              </div>
              <p className="mt-2 text-xs text-ink-500">Mỗi kênh được tính riêng trên doanh thu hoặc số đơn của chính kênh đó. Bán lẻ dùng doanh thu đơn Hoàn thành (gồm phí ship thu khách).</p>
            </fieldset>
          </section>
        )}

        <fieldset className="rounded-lg border border-ink-100 p-3">
          <legend className="px-1 text-xs font-semibold text-ink-700">VAT</legend>
          <div className="grid gap-3 sm:grid-cols-3 sm:items-end">
            <Field error={problemOf(problems, 'Thuế VAT')} label="Thuế suất VAT (%)"><input inputMode="decimal" value={form.vat_rate} onChange={(e) => set('vat_rate', dec(e.target.value))} placeholder="0" /></Field>
            <label className="inline-flex items-center gap-2 text-sm"><input type="checkbox" checked={form.vat_included} onChange={(e) => set('vat_included', e.target.checked)} />Số tiền đã gồm VAT</label>
            <label className="inline-flex items-center gap-2 text-sm"><input type="checkbox" checked={form.deduct_vat} onChange={(e) => set('deduct_vat', e.target.checked)} />VAT được khấu trừ</label>
          </div>
          <p className="mt-2 text-xs text-ink-500">
            VAT chỉ được tách khỏi chi phí khi <strong>số tiền đã gồm VAT</strong> VÀ <strong>được khấu trừ</strong>. Hệ thống không tự cộng thêm VAT. Ví dụ: 22.000 đã gồm VAT 10% và được khấu trừ → chi phí vào P&L là 20.000; nếu không khấu trừ vẫn tính 22.000.
          </p>
          {form.kind === 'fixed' && amountNum > 0 && (
            <p className="num mt-2 text-sm" aria-live="polite">Chi phí tính vào P&L: <strong>{fmtVnd(counted)}</strong>{counted !== amountNum && <span className="text-ink-500"> (đã tách VAT {fmtNum(amountNum - counted)})</span>}</p>
          )}
          {form.kind === 'variable' && <p className="mt-2 text-xs text-ink-500">Với biến phí, VAT được xử lý trên số phí tính ra của từng ngày / từng đơn.</p>}
        </fieldset>
      </div>
    </Modal>
  )
}
