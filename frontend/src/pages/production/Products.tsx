// "Thiết lập sản phẩm": shared photo + default goods type per code, own photo per colour.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { AddSkuModal } from '../../components/production-add-sku'
import { readOrderDraft } from '../../components/production-order-draft'
import { GOODS_TYPES, matches, type Profile } from '../../components/production-model'
import { ProductThumb, ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, toastResult } from '../../components/ui'
import { get, post, upload } from '../../lib/api'
import { useKept } from '../../lib/kept'

interface Target { code: string; color: string; version: number; goods: string | null; hasImage: boolean }

/** Browser-side resize: longest edge 1600px, JPEG, white background. */
async function shrink(file: File): Promise<File> {
  if (file.size > 20 * 1024 * 1024) throw new Error('Ảnh gốc tối đa 20 MB.')
  const bitmap = await createImageBitmap(file)
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale)
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height); ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  for (const quality of [0.86, 0.72, 0.6, 0.45]) {
    const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, 'image/jpeg', quality))
    if (blob && blob.size <= 2 * 1024 * 1024) return new File([blob], file.name.replace(/\.\w+$/, '') + '.jpg', { type: 'image/jpeg' })
  }
  throw new Error('Không nén được ảnh xuống dưới 2 MB.')
}

export default function ProductionProducts() {
  const qc = useQueryClient()
  const perms = usePermissions()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [adding, setAdding] = useState(params.get('add') === '1')
  const backToOrder = params.get('return') === 'order' && !!readOrderDraft()
  const [created, setCreated] = useState('')
  const [search, setSearch] = useKept('ProductionProducts.search', '')
  const [only, setOnly] = useKept('ProductionProducts.only', '')
  const [open, setOpen] = useState<Set<string>>(new Set())
  const [target, setTarget] = useState<Target | null>(null)
  const [append, setAppend] = useState<{ code: string; color: string; sizes: string[] } | null>(null)
  const q = useQuery({ queryKey: ['production', 'profiles'], queryFn: () => get<Profile[]>('/production/profiles') })
  const rows = (q.data ?? []).filter((p) => (!search || matches(`${p.product_code} ${p.name} ${p.colors.map((c) => c.color).join(' ')}`, search)) &&
    (!only || (only === 'none' ? !p.goods_type : only === 'noimage' ? !p.image_url : only === 'nocolor' ? p.colors.some((c) => !c.image_url) : p.goods_type === only)))
  const addSizes = useMutation({ meta: { success: 'Đã thêm size vào danh mục.' },
    mutationFn: (a: { code: string; color: string; sizes: string[] }) => post<{ created: number }>('/production/catalogue', { mode: 'append', product_code: a.code, colors: [a.color], sizes: a.sizes }),
    onSuccess: () => { setAppend(null); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  return (
    <>
      <PageHeader title="SKU & ảnh" subtitle="Tạo sản phẩm mới, ảnh nhận diện và loại hàng (In / Trơn)."
        actions={perms.plan ? <Button onClick={() => setAdding(true)}><Plus className="h-4 w-4" />Thêm sản phẩm mới</Button> : undefined} />
      <div className="space-y-6">
        <ReadOnlyNotice need="plan" />
        {backToOrder && (
          <Notice tone="info"><span className="flex flex-wrap items-center gap-3">Bạn đang lập dở một lệnh sản xuất.{created && <b>{created}</b>}
            <Button size="sm" onClick={() => navigate('/production/orders/new?resume=1')}>Quay lại lệnh sản xuất</Button></span></Notice>
        )}
        <Card>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Tìm mã / tên / màu (không cần dấu)" className="min-w-[14rem] flex-1"><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></Field>
            <Field label="Lọc"><select value={only} onChange={(e) => setOnly(e.target.value)}><option value="">Tất cả</option>{GOODS_TYPES.map((g) => <option key={g}>{g}</option>)}<option value="none">Chưa chọn loại</option><option value="noimage">Thiếu ảnh chung</option><option value="nocolor">Có màu thiếu ảnh riêng</option></select></Field>
          </div>
        </Card>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {q.data && rows.length === 0 && <Empty>Chưa có mã sản phẩm phù hợp.</Empty>}
        <div className="grid gap-4 lg:grid-cols-2">
          {rows.map((p) => (
            <Card key={p.product_code}>
              <div className="flex items-start gap-3">
                <ProductThumb url={p.image_url} source="color" label={p.product_code} />
                <div className="min-w-0 flex-1"><div className="font-bold">{p.product_code}</div><div className="truncate text-sm text-ink-500">{p.name}</div><Badge tone={p.goods_type ? 'brand' : 'gray'}>{p.goods_type ?? 'Chưa chọn loại'}</Badge></div>
                {perms.plan && <Button size="sm" variant="secondary" onClick={() => setTarget({ code: p.product_code, color: '', version: p.version, goods: p.goods_type, hasImage: !!p.image_url })}>Thiết lập</Button>}
              </div>
              <button type="button" className="mt-2 text-sm underline" aria-expanded={open.has(p.product_code)} onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(p.product_code)) n.delete(p.product_code); else n.add(p.product_code); return n })}>Ảnh theo màu ({p.colors.length})</button>
              {(open.has(p.product_code) || !!search) && (
                <ul className="mt-2 divide-y divide-ink-100">
                  {p.colors.map((c) => (
                    <li key={c.key} className="flex flex-wrap items-center gap-2 py-2">
                      <ProductThumb url={c.image_url ?? p.image_url} source={c.image_url ? 'color' : 'common'} label={`${p.product_code} ${c.color}`} />
                      <div className="min-w-0 flex-1 text-sm"><div>{c.color}</div><div className="flex gap-1">{c.sizes.map((s) => <Badge key={s}>{s}</Badge>)}</div></div>
                      {perms.plan && c.sizes.length < 4 && <Button size="sm" variant="ghost" onClick={() => { addSizes.reset(); setAppend({ code: p.product_code, color: c.color, sizes: ['S', 'M', 'L', 'XL'].filter((s) => !c.sizes.includes(s)) }) }}>Thêm size</Button>}
                      {perms.plan && <Button size="sm" variant="ghost" onClick={() => setTarget({ code: p.product_code, color: c.color, version: c.version, goods: null, hasImage: !!c.image_url })}>Ảnh màu</Button>}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ))}
        </div>
      </div>
      {adding && <AddSkuModal onClose={() => { setAdding(false); if (params.get('add')) setParams((p) => { p.delete('add'); return p }, { replace: true }) }}
        onSaved={(m) => { setAdding(false); setCreated(m); toastResult(m); if (params.get('add')) setParams((p) => { p.delete('add'); return p }, { replace: true }) }} />}
      {target && <PhotoModal target={target} onClose={() => setTarget(null)} />}
      <Modal open={!!append} title="Thêm size còn thiếu" onClose={() => setAppend(null)} footer={<><Button variant="secondary" onClick={() => setAppend(null)}>Đóng</Button><Button loading={addSizes.isPending} onClick={() => append && addSizes.mutate(append)}>Tạo {append?.sizes.length} SKU</Button></>}>
        <p className="text-sm">Tạo SKU <b>{append?.code} · {append?.color}</b> cho size {append?.sizes.join(', ')}. SKU đã có giữ nguyên.</p>
        <ErrorBox error={addSizes.error} />
      </Modal>
    </>
  )
}

function PhotoModal({ target, onClose }: { target: Target; onClose: () => void }) {
  const qc = useQueryClient()
  const [goods, setGoods] = useState(target.goods ?? '')
  const [file, setFile] = useState<File | null>(null)
  const [remove, setRemove] = useState(false)
  const save = useMutation({ meta: { success: 'Đã lưu hồ sơ sản phẩm.' },
    mutationFn: async () => {
      const form = new FormData()
      form.append('product_code', target.code)
      form.append('color', target.color)
      form.append('version', String(target.version))
      if (!target.color) { form.append('goods_type', goods); form.append('set_goods_type', 'true') }
      if (remove) form.append('remove_image', 'true')
      else if (file) form.append('image', await shrink(file))
      return upload('/production/profiles', form)
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['production'] }); onClose() },
  })
  return (
    <Modal open title={target.color ? `Ảnh màu ${target.code} · ${target.color}` : `Thiết lập ${target.code}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng, không lưu</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Lưu</Button></>}>
      <div className="space-y-3">
        {!target.color && <Field label="Loại hàng mặc định"><select value={goods} onChange={(e) => setGoods(e.target.value)}><option value="">Chưa thiết lập</option>{GOODS_TYPES.map((g) => <option key={g}>{g}</option>)}</select></Field>}
        <Field label="Ảnh JPEG / PNG / WebP (tự thu nhỏ còn tối đa 2 MB)"><input type="file" accept="image/jpeg,image/png,image/webp" disabled={remove} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
        {target.hasImage && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={remove} onChange={(e) => setRemove(e.target.checked)} />Gỡ ảnh hiện tại (chỉ gỡ ảnh này)</label>}
        <Notice tone="info">Đổi loại mặc định không đổi loại hàng đã lưu trên lệnh cũ. Ảnh trên lệnh cũ hiển thị theo ảnh hiện tại.</Notice>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
