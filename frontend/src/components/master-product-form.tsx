import { useMutation } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useId, useState, type FormEvent } from 'react'
import { ApiError, post, put } from '../lib/api'
import { Button, ErrorBox, Field, Modal, problemOf } from './ui'
import { CODE_HINT, CODE_RE, normCode, rowKey, type MasterStatus, type ProductDto } from './master-model'
import { StatusSelect } from './master-ui'

interface SkuRow { key: string; sku_code: string; variation: string; list_price: string; barcode: string; status: MasterStatus }
interface FormState { code: string; name: string; category: string; unit: string; status: MasterStatus; cost_parent_code: string; note: string; skus: SkuRow[] }

const blankSku = (): SkuRow => ({ key: rowKey(), sku_code: '', variation: '', list_price: '', barcode: '', status: 'active' })

function fromProduct(p: ProductDto | null): FormState {
  if (!p) return { code: '', name: '', category: '', unit: 'cái', status: 'active', cost_parent_code: '', note: '', skus: [] }
  return {
    code: p.code, name: p.name, category: p.category, unit: p.unit, status: p.status, cost_parent_code: p.cost_parent_code, note: p.note,
    skus: p.skus.map((s) => ({ key: rowKey(), sku_code: s.sku_code, variation: s.variation, list_price: s.list_price == null ? '' : String(s.list_price), barcode: s.barcode, status: s.status })),
  }
}

function toBody(f: FormState) {
  return {
    code: f.code.trim(), name: f.name.trim(), category: f.category.trim(), unit: f.unit.trim() || 'cái', status: f.status,
    cost_parent_code: f.cost_parent_code.trim(), note: f.note.trim(),
    skus: f.skus.map((s) => ({
      sku_code: s.sku_code.trim(), variation: s.variation.trim(), list_price: s.list_price.trim() === '' ? null : Number(s.list_price),
      barcode: s.barcode.trim(), status: s.status,
    })),
  }
}

function validate(f: FormState): string[] {
  const errs: string[] = []
  if (!CODE_RE.test(f.code.trim())) errs.push('Mã sản phẩm không hợp lệ. ' + CODE_HINT)
  if (!f.name.trim()) errs.push('Tên sản phẩm là bắt buộc.')
  if (f.cost_parent_code.trim() && !CODE_RE.test(f.cost_parent_code.trim())) errs.push('Mã cấu trúc giá vốn không hợp lệ. ' + CODE_HINT)
  const seen = new Set<string>()
  f.skus.forEach((s, i) => {
    const c = s.sku_code.trim().toUpperCase()
    if (!CODE_RE.test(c)) errs.push(`SKU dòng ${i + 1}: mã không hợp lệ. ${CODE_HINT}`)
    else if (seen.has(c)) errs.push(`Mã SKU "${c}" bị lặp trong cùng sản phẩm.`)
    seen.add(c)
    if (s.list_price.trim() !== '' && !/^\d{1,10}$/.test(s.list_price.trim())) errs.push(`SKU dòng ${i + 1}: giá niêm yết phải là số nguyên không âm.`)
  })
  return errs
}

export function ProductFormModal({ product, onClose, onSaved }: { product: ProductDto | null; onClose: () => void; onSaved: (p: ProductDto) => void }) {
  const [f, setF] = useState<FormState>(() => fromProduct(product))
  const [problems, setProblems] = useState<string[]>([])
  const formId = useId()
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }))
  const setSku = (key: string, patch: Partial<SkuRow>) => setF((s) => ({ ...s, skus: s.skus.map((r) => (r.key === key ? { ...r, ...patch } : r)) }))

  const save = useMutation({
    mutationFn: async () => {
      const body = toBody(f)
      if (!product) return post<ProductDto>('/master/products', body)
      return put<ProductDto>(`/master/products/${product.id}`, body)
    },
    onSuccess: onSaved,
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    const errs = validate(f)
    setProblems(errs)
    if (!errs.length) save.mutate()
  }

  const dup = save.error instanceof ApiError && save.error.status === 409

  return (
    <Modal
      open wide title={product ? `Sửa sản phẩm: ${product.code}` : 'Thêm sản phẩm'} onClose={onClose}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Hủy</Button>
          <Button type="submit" form={formId} loading={save.isPending}>{product ? 'Lưu thay đổi' : 'Tạo sản phẩm'}</Button>
        </>
      )}
    >
      <form id={formId} onSubmit={submit} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field error={problemOf(problems, 'Mã sản phẩm không hợp lệ')} label="Mã sản phẩm *" hint={CODE_HINT}>
            <input value={f.code} onChange={(e) => set('code', normCode(e.target.value))} maxLength={60} required autoFocus autoComplete="off" />
          </Field>
          <Field error={problemOf(problems, 'Tên sản phẩm')} label="Tên sản phẩm *"><input value={f.name} onChange={(e) => set('name', e.target.value)} maxLength={300} required /></Field>
          <Field label="Danh mục"><input value={f.category} onChange={(e) => set('category', e.target.value)} maxLength={100} placeholder="VD: Thời trang" /></Field>
          <Field label="Đơn vị tính"><input value={f.unit} onChange={(e) => set('unit', e.target.value)} maxLength={30} placeholder="cái" /></Field>
          <StatusSelect value={f.status} onChange={(v) => set('status', v)} />
          <Field error={problemOf(problems, 'Mã cấu trúc giá vốn không hợp lệ')} label="Mã cấu trúc giá vốn" hint="Mã cấu trúc giá vốn ở Tài chính > Giá vốn; để trống = dùng mã sản phẩm.">
            <input value={f.cost_parent_code} onChange={(e) => set('cost_parent_code', normCode(e.target.value))} maxLength={60} placeholder={f.code || 'Mặc định = mã sản phẩm'} autoComplete="off" />
          </Field>
        </div>
        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>

        <div>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-ink-800">SKU / phân loại ({f.skus.length})</h4>
            <Button type="button" size="sm" variant="secondary" onClick={() => setF((s) => ({ ...s, skus: [...s.skus, blankSku()] }))}><Plus className="h-4 w-4" />Thêm SKU</Button>
          </div>
          {f.skus.length === 0 && <p className="rounded-lg border border-dashed border-ink-300 p-4 text-center text-xs text-ink-500">Chưa có SKU. Bấm "Thêm SKU" để khai báo từng phân loại (màu, size, set…).</p>}
          <div className="space-y-2">
            {f.skus.map((s, i) => (
              <div key={s.key} className="grid grid-cols-2 gap-2 rounded-lg border border-ink-100 p-2 sm:grid-cols-[1.3fr_1.3fr_1fr_1fr_0.9fr_auto] sm:items-end">
                <Field error={problemOf(problems, `SKU dòng ${i + 1}: mã`) ?? problemOf(problems, `"${s.sku_code.trim().toUpperCase()}" bị lặp`)} label={i === 0 ? 'Mã SKU *' : 'Mã SKU'} className="col-span-2 sm:col-span-1">
                  <input value={s.sku_code} onChange={(e) => setSku(s.key, { sku_code: normCode(e.target.value) })} maxLength={60} autoComplete="off" aria-label={`Mã SKU dòng ${i + 1}`} />
                </Field>
                <Field label="Phân loại" className="col-span-2 sm:col-span-1"><input value={s.variation} onChange={(e) => setSku(s.key, { variation: e.target.value })} maxLength={300} aria-label={`Phân loại dòng ${i + 1}`} /></Field>
                <Field error={problemOf(problems, `SKU dòng ${i + 1}: giá`)} label="Giá niêm yết (₫)"><input inputMode="numeric" value={s.list_price} onChange={(e) => setSku(s.key, { list_price: e.target.value.replace(/\D/g, '') })} aria-label={`Giá niêm yết dòng ${i + 1}`} /></Field>
                <Field label="Barcode"><input value={s.barcode} onChange={(e) => setSku(s.key, { barcode: e.target.value })} maxLength={60} aria-label={`Barcode dòng ${i + 1}`} /></Field>
                <Field label="Trạng thái">
                  <select value={s.status} onChange={(e) => setSku(s.key, { status: e.target.value as MasterStatus })} aria-label={`Trạng thái SKU dòng ${i + 1}`}>
                    <option value="active">Đang dùng</option><option value="inactive">Ngừng dùng</option>
                  </select>
                </Field>
                <div className="col-span-2 flex justify-end sm:col-span-1">
                  <Button type="button" size="sm" variant="ghost" aria-label={`Xóa SKU dòng ${i + 1}`} onClick={() => setF((x) => ({ ...x, skus: x.skus.filter((r) => r.key !== s.key) }))}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                </div>
              </div>
            ))}
          </div>
          <p className="mt-1 text-xs text-ink-500">Mã SKU là duy nhất trong cả workspace, không được lặp giữa các sản phẩm.</p>
        </div>

        {problems.length > 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="alert">
            <ul className="list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </div>
        )}
        <ErrorBox error={save.error} />
        {dup && <p className="text-xs text-ink-500">Mã sản phẩm hoặc mã SKU đã tồn tại trong workspace. Hãy đổi sang mã khác.</p>}
      </form>
    </Modal>
  )
}
