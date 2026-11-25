import { useMutation } from '@tanstack/react-query'
import { CheckCircle2, Plus, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { post, put } from '../lib/api'
import { fmtNum, fmtVnd } from '../lib/format'
import { Badge, Button, Card, ErrorBox, Field, Modal, Notice } from './ui'
import {
  blankVariant, fromStructure, toStructure,
  type CostResolveResult, type QuantityMode, type StructureDto, type StructureForm, type VariantForm,
} from './costs-model'

const digits = (s: string) => s.replace(/\D/g, '')

export function StructureEditor({ initial, parentLocked, existingCodes, onClose, onSaved }:
  { initial: { parent_code: string; name: string; structure: StructureDto | null }; parentLocked: boolean; existingCodes: string[]; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState<StructureForm>(() => fromStructure(initial.parent_code, initial.name, initial.structure))
  const [validation, setValidation] = useState<{ ok: boolean; errors: string[] } | null>(null)
  const [sku, setSku] = useState('')
  const [qty, setQty] = useState('1')

  const setVariant = (id: string, patch: Partial<VariantForm>) => {
    setValidation(null)
    setForm((f) => ({ ...f, variants: f.variants.map((v) => (v.uid === id ? { ...v, ...patch } : v)) }))
  }
  const code = form.parent_code.trim().toUpperCase()
  const body = () => ({ parent_code: code, name: form.name.trim(), structure: toStructure(form) })
  const keys = useMemo(() => form.variants.map((v) => v.key.trim()).filter(Boolean), [form.variants])
  const overwrites = !parentLocked && code !== '' && existingCodes.includes(code)

  const validate = useMutation({
    mutationFn: () => post<{ ok: boolean; errors: string[] }>('/costs/validate', body()),
    onSuccess: (r) => setValidation(r),
  })
  const save = useMutation({
    mutationFn: () => put('/costs/structures', body()),
    onSuccess: () => onSaved(),
  })
  const test = useMutation({
    mutationFn: () => post<CostResolveResult>('/costs/resolve', { parent_code: code || 'TEST', sku_text: sku, quantity: Math.max(1, Number(qty) || 1), structure: toStructure(form) }),
  })

  return (
    <Modal
      open wide title={parentLocked ? `Cấu trúc giá vốn ${code}` : 'Cấu trúc giá vốn mới'} onClose={onClose}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Đóng</Button>
          <Button variant="secondary" loading={validate.isPending} onClick={() => validate.mutate()}>Kiểm tra cấu trúc</Button>
          <Button loading={save.isPending} disabled={code.length < 3} onClick={() => save.mutate()}>Lưu cấu trúc</Button>
        </>
      )}
    >
      <div className="space-y-5">
        <Notice tone="info">
          Giá vốn luôn là giá của <strong>cả đơn vị bán</strong> (một set, một combo, một cái quần…). Đơn đã lưu giữ nguyên giá cũ; sửa cấu trúc chỉ áp dụng cho đơn mới và khi bạn bấm "Lấy lại giá hiện tại".
        </Notice>
        {overwrites && <Notice tone="warning">Mã {code} đã có cấu trúc. Lưu sẽ ghi đè cấu trúc hiện tại.</Notice>}
        <ErrorBox error={save.error} />
        <ErrorBox error={validate.error} />
        {validation && (validation.ok
          ? <Notice tone="success">Cấu trúc hợp lệ, có thể lưu.</Notice>
          : <Notice tone="danger"><p className="font-medium">Cấu trúc chưa hợp lệ:</p><ul className="mt-1 list-disc pl-5">{validation.errors.map((e) => <li key={e}>{e}</li>)}</ul></Notice>)}

        <section className="grid gap-3 sm:grid-cols-2" aria-label="Thông tin chung">
          <Field label="Mã cha *" hint="VD: MIU25, MIU68, MAN86 (từ 3 ký tự, tự viết hoa)."><input value={form.parent_code} disabled={parentLocked} maxLength={40} onChange={(e) => setForm((f) => ({ ...f, parent_code: e.target.value }))} /></Field>
          <Field label="Tên hiển thị"><input value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} placeholder="VD: Bộ MIU25" /></Field>
        </section>

        <section className="space-y-3" aria-label="Phân loại">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-ink-800">Phân loại / đơn vị bán ({form.variants.length}/30)</h4>
            <Button size="sm" variant="secondary" disabled={form.variants.length >= 30} onClick={() => setForm((f) => ({ ...f, variants: [...f.variants, blankVariant()] }))}><Plus className="h-4 w-4" />Thêm phân loại</Button>
          </div>
          {form.variants.map((v, i) => {
            const perShirt = v.quantity_mode === 'sku-shirts'
            const others = keys.filter((k) => k.toUpperCase() !== v.key.trim().toUpperCase())
            return (
              <fieldset key={v.uid} className="min-w-0 rounded-lg border border-ink-100 p-3">
                <legend className="px-1 text-xs font-semibold text-ink-700">Phân loại {i + 1}{v.key ? `: ${v.key}` : ''}</legend>
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field label="Khóa (key) *" hint="Duy nhất; có thể xuất hiện trong tên SKU."><input value={v.key} onChange={(e) => setVariant(v.uid, { key: e.target.value })} placeholder="VD: SET" /></Field>
                  <Field label="Tên"><input value={v.name} onChange={(e) => setVariant(v.uid, { name: e.target.value })} placeholder="VD: Set bộ" /></Field>
                  <Field label="Đơn vị bán"><input value={v.unit} onChange={(e) => setVariant(v.uid, { unit: e.target.value })} placeholder="bộ, áo, quần…" /></Field>
                  <Field label="Từ khóa nhận diện * (cách nhau bằng dấu phẩy)" hint="Từ khóa xuất hiện trong tên SKU để chọn phân loại này (1 đến 20). Không phân biệt hoa thường và dấu." className="sm:col-span-3">
                    <input value={v.aliases} onChange={(e) => setVariant(v.uid, { aliases: e.target.value })} placeholder="set bộ, bộ" />
                  </Field>
                  <Field
                    label="Cách tính theo số lượng"
                    hint={perShirt
                      ? 'sku-shirts: giá nhập là giá của MỘT áo; hệ thống nhân với số áo đọc từ tên SKU (VD "2 Áo" → 2 lần).'
                      : 'sale-unit: giá nhập là giá của CẢ đơn vị bán (cả set / combo), không nhân thêm theo tên SKU.'}
                    className="sm:col-span-2"
                  >
                    <select value={v.quantity_mode} onChange={(e) => { const m = e.target.value as QuantityMode; setVariant(v.uid, m === 'sku-shirts' ? { quantity_mode: m, price_mode: 'fixed', shirts: '1', pants: '0', other: '0' } : { quantity_mode: m }) }}>
                      <option value="sale-unit">sale-unit: giá của cả đơn vị bán</option>
                      <option value="sku-shirts">sku-shirts: giá của MỘT áo × số áo trong tên SKU</option>
                    </select>
                  </Field>
                  <Field label="Cách tạo giá">
                    <select value={v.price_mode} disabled={perShirt} onChange={(e) => setVariant(v.uid, { price_mode: e.target.value as 'fixed' | 'components' })}>
                      <option value="fixed">fixed: nhập giá cố định</option>
                      <option value="components">components: cộng từ phân loại khác</option>
                    </select>
                  </Field>
                </div>

                {v.price_mode === 'fixed' ? (
                  <div className="mt-3 grid gap-3 sm:grid-cols-4">
                    <Field label={perShirt ? 'Giá một áo (₫) *' : 'Giá cả đơn vị bán (₫) *'}><input inputMode="numeric" value={v.amount} onChange={(e) => setVariant(v.uid, { amount: digits(e.target.value) })} /></Field>
                    {!perShirt && (
                      <>
                        <Field label="Số áo / đơn vị"><input inputMode="numeric" value={v.shirts} onChange={(e) => setVariant(v.uid, { shirts: digits(e.target.value) })} /></Field>
                        <Field label="Số quần / đơn vị"><input inputMode="numeric" value={v.pants} onChange={(e) => setVariant(v.uid, { pants: digits(e.target.value) })} /></Field>
                        <Field label="Món khác / đơn vị"><input inputMode="numeric" value={v.other} onChange={(e) => setVariant(v.uid, { other: digits(e.target.value) })} /></Field>
                      </>
                    )}
                  </div>
                ) : (
                  <div className="mt-3 space-y-2">
                    <div className="text-xs font-medium text-ink-500">Thành phần (giá = tổng giá thành phần × số lượng; số áo/quần cũng cộng theo)</div>
                    {v.components.map((c, ci) => (
                      <div key={c.uid} className="flex flex-wrap items-end gap-2">
                        <Field label={`Thành phần ${ci + 1}`} className="min-w-[10rem] flex-1">
                          <select value={c.key} onChange={(e) => setVariant(v.uid, { components: v.components.map((x) => (x.uid === c.uid ? { ...x, key: e.target.value } : x)) })}>
                            <option value="">Chọn phân loại…</option>
                            {c.key && !others.includes(c.key) && <option value={c.key}>{c.key} (không tồn tại)</option>}
                            {others.map((k) => <option key={k} value={k}>{k}</option>)}
                          </select>
                        </Field>
                        <Field label="Số lượng" className="w-24"><input inputMode="numeric" value={c.qty} onChange={(e) => setVariant(v.uid, { components: v.components.map((x) => (x.uid === c.uid ? { ...x, qty: digits(e.target.value) } : x)) })} /></Field>
                        <Button size="sm" variant="ghost" aria-label={`Xóa thành phần ${ci + 1}`} onClick={() => setVariant(v.uid, { components: v.components.filter((x) => x.uid !== c.uid) })}><Trash2 className="h-4 w-4" /></Button>
                      </div>
                    ))}
                    <Button size="sm" variant="secondary" onClick={() => setVariant(v.uid, { components: [...v.components, { uid: `c${Date.now()}${v.components.length}`, key: '', qty: '1' }] })}><Plus className="h-4 w-4" />Thêm thành phần</Button>
                  </div>
                )}

                <div className="mt-3 flex justify-end">
                  <Button size="sm" variant="ghost" disabled={form.variants.length <= 1} aria-label={`Xóa phân loại ${i + 1}`} onClick={() => { setValidation(null); setForm((f) => ({ ...f, variants: f.variants.filter((x) => x.uid !== v.uid) })) }}><Trash2 className="h-4 w-4" />Xóa phân loại</Button>
                </div>
              </fieldset>
            )
          })}
        </section>

        <section aria-label="Chính sách tên cũ" className="rounded-lg border border-ink-100 p-3">
          <label className="inline-flex items-center gap-2 text-sm font-medium text-ink-800">
            <input type="checkbox" checked={form.lp_enabled} onChange={(e) => setForm((f) => ({ ...f, lp_enabled: e.target.checked }))} />
            Dùng chính sách giá cho tên cũ (legacy)
          </label>
          <p className="mt-1 text-xs text-ink-500">Dành cho tên phân loại cũ chỉ có màu và size (VD "Đen, M (&lt;54kg)") không có khóa hay từ khóa nào khớp: tính giá một áo cố định × số áo trong tên. Tên lạ không được kế thừa giá này, sẽ báo "cần kiểm tra".</p>
          {form.lp_enabled && (
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <Field label="Giá một áo (₫)"><input inputMode="numeric" value={form.lp_price} onChange={(e) => setForm((f) => ({ ...f, lp_price: digits(e.target.value) }))} /></Field>
              <Field label="Ghi nhận theo phân loại (key)">
                <select value={form.lp_variant} onChange={(e) => setForm((f) => ({ ...f, lp_variant: e.target.value }))}>
                  <option value="">Không chọn</option>{keys.map((k) => <option key={k} value={k}>{k}</option>)}
                </select>
              </Field>
            </div>
          )}
        </section>

        <Card title="Thử khớp SKU (dùng cấu trúc đang soạn, chưa cần lưu)">
          <div className="grid gap-3 sm:grid-cols-[1fr_6rem_auto] sm:items-end">
            <Field label="Tên SKU / phân loại"><input value={sku} onChange={(e) => setSku(e.target.value)} placeholder='VD: Set bộ, Lẻ quần, 2 Áo (Dài tay)' /></Field>
            <Field label="Số lượng"><input inputMode="numeric" value={qty} onChange={(e) => setQty(digits(e.target.value))} /></Field>
            <Button variant="secondary" loading={test.isPending} onClick={() => test.mutate()}>Thử khớp</Button>
          </div>
          <div className="mt-3" aria-live="polite">
            <ErrorBox error={test.error} />
            {test.data && <ResolveView r={test.data} />}
          </div>
        </Card>
      </div>
    </Modal>
  )
}

function ResolveView({ r }: { r: CostResolveResult }) {
  if (r.status !== 'ok') {
    return <Notice tone="warning"><strong>Cần kiểm tra:</strong> {r.reason}</Notice>
  }
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <Badge tone="green"><CheckCircle2 className="mr-1 h-3 w-3" />Khớp: {r.variant_key}</Badge>
      {r.policy && <Badge tone="blue">Chính sách: {r.policy === 'legacy-per-shirt' ? 'giá tên cũ (một áo)' : r.policy}</Badge>}
      <span className="num">Giá vốn 1 đơn vị bán: <strong>{fmtVnd(r.unit_cost)}</strong></span>
      <span className="num">Tổng giá vốn: <strong>{fmtVnd(r.total_cost)}</strong></span>
      <span className="num text-ink-700">{fmtNum(r.shirts)} áo · {fmtNum(r.pants)} quần{r.other ? ` · ${fmtNum(r.other)} món khác` : ''}</span>
    </div>
  )
}
