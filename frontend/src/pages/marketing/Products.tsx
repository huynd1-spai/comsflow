import { useMutation, useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Grid3x3, Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { onlyDigits } from '../../components/marketing-model'
import { LIFECYCLES, type Family } from '../../components/marketing-ref-model'
import { Flash, ReadOnlyNote, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td, Pagination, Copyable } from '../../components/ui'
import { get, post } from '../../lib/api'
import { fmtNum, fmtVnd } from '../../lib/format'
import { useKept } from '../../lib/kept'
import { usePageSize } from '../../lib/prefs'

interface Row { key: number; sku_code: string; color: string; size: string; cost: string; lifecycle: string; version: number; saved: boolean; hint: string }
let nextKey = 1
const ORIGIN: Record<string, string> = { sku: 'giá riêng của SKU', structure: 'theo cấu trúc giá vốn', 'unit-cost': 'theo bảng giá vốn' }

function FamilyModal({ family, onClose, onSaved }: { family: Family | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const id = useId()
  const [head, setHead] = useState({ code: family?.code ?? '', name: family?.name ?? '', notes: family?.notes ?? '' })
  const [matrix, setMatrix] = useState({ colors: '', sizes: 'S, M, L', cost: '', lifecycle: 'Mở bán' })
  const [rows, setRows] = useState<Row[]>(() => family?.variants.map((v) => ({ key: nextKey++, sku_code: v.sku_code, color: v.color, size: v.size, cost: v.override_cost == null ? '' : String(v.override_cost), lifecycle: v.lifecycle || 'Mở bán', version: v.version, saved: true, hint: v.override_cost == null && v.unit_cost != null ? `Đang lấy ${fmtVnd(v.unit_cost)} (${ORIGIN[v.cost_origin] ?? v.cost_origin})` : v.variation })) ?? [])
  // only rows the user actually changed (plus new ones) are sent, so opening a big family does not rewrite every SKU
  const [touched, setTouched] = useState<Set<number>>(new Set())
  const setRow = (key: number, patch: Partial<Row>) => { setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r))); setTouched((t) => new Set(t).add(key)) }
  const blank = (patch: Partial<Row> = {}): Row => ({ key: nextKey++, sku_code: '', color: '', size: '', cost: matrix.cost, lifecycle: matrix.lifecycle, version: 0, saved: false, hint: '', ...patch })
  const build = useMutation({ meta: { success: 'Đã tạo ma trận SKU.' },
    mutationFn: () => post<{ variants: { sku_code: string; color: string; size: string }[] }>('/marketing/products/matrix', { product_code: head.code, colors: matrix.colors, sizes: matrix.sizes, existing: rows.map((r) => r.sku_code) }),
    onSuccess: (r) => setRows((rs) => [...rs, ...r.variants.map((v) => blank(v))]),
  })
  const changed = rows.filter((r) => !r.saved || touched.has(r.key))
  const payload = changed.length ? changed : rows.slice(0, 1) // a header-only edit still needs one SKU
  const save = useMutation({
    mutationFn: () => post<{ created: number; updated: number }>('/marketing/products/bulk-upsert', { product_code: head.code, name: head.name, notes: head.notes, variants: payload.map((r) => ({ sku_code: r.sku_code, color: r.color, size: r.size, unit_cost: r.cost === '' ? null : Number(r.cost), lifecycle: r.lifecycle, version: r.version })) }),
    onSuccess: (r) => onSaved(`Đã lưu ${r.created} SKU mới, cập nhật ${r.updated} SKU.`),
  })
  return (
    <Modal open wide title={family ? `Quản lý SKU · ${family.code}` : 'Tạo sản phẩm cha và SKU'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={id} loading={save.isPending} disabled={!rows.length || payload.length > 200}>Lưu {changed.length || ''} SKU</Button></>)}>
      <form id={id} onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Mã sản phẩm cha *"><input value={head.code} onChange={(e) => setHead((s) => ({ ...s, code: e.target.value.toUpperCase() }))} readOnly={!!family} required /></Field>
          <Field label="Tên sản phẩm *"><input value={head.name} onChange={(e) => setHead((s) => ({ ...s, name: e.target.value }))} required maxLength={160} /></Field>
        </div>
        <Field label="Ghi chú chung"><textarea rows={2} value={head.notes} onChange={(e) => setHead((s) => ({ ...s, notes: e.target.value }))} /></Field>
        <fieldset className="space-y-3 rounded-lg border border-ink-100 p-3">
          <legend className="px-1 text-sm font-semibold">Tạo nhanh theo ma trận màu × size</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Màu (cách nhau dấu phẩy)" hint="VD: Đen:DEN, Trắng:TRANG, Ghi tây"><textarea rows={2} value={matrix.colors} onChange={(e) => setMatrix((s) => ({ ...s, colors: e.target.value }))} /></Field>
            <Field label="Size"><input value={matrix.sizes} onChange={(e) => setMatrix((s) => ({ ...s, sizes: e.target.value }))} /></Field>
            <Field label="Giá vốn riêng cho SKU mới (để trống = theo bảng giá vốn)"><input inputMode="numeric" value={matrix.cost} onChange={(e) => setMatrix((s) => ({ ...s, cost: onlyDigits(e.target.value) }))} /></Field>
            <Field label="Trạng thái cho SKU mới"><select value={matrix.lifecycle} onChange={(e) => setMatrix((s) => ({ ...s, lifecycle: e.target.value }))}>{LIFECYCLES.map((x) => <option key={x}>{x}</option>)}</select></Field>
          </div>
          <div className="flex flex-wrap gap-2"><Button type="button" size="sm" variant="secondary" loading={build.isPending} onClick={() => build.mutate()}><Grid3x3 className="h-3.5 w-3.5" />Tạo ma trận SKU</Button><Button type="button" size="sm" variant="ghost" onClick={() => setRows((rs) => [...rs, blank()])}><Plus className="h-3.5 w-3.5" />Thêm một dòng</Button></div>
          <ErrorBox error={build.error} />
        </fieldset>
        <div className="max-h-96 overflow-auto">
          <Table head={[{ label: 'SKU' }, { label: 'Màu' }, { label: 'Size' }, { label: 'Giá vốn riêng' }, { label: 'Trạng thái' }, { label: '' }]}>
            {rows.map((r) => (
              <tr key={r.key} className="field align-top">
                <Td><input className="min-w-[10rem]" aria-label="Mã SKU" value={r.sku_code} readOnly={r.saved} onChange={(e) => setRow(r.key, { sku_code: e.target.value.toUpperCase() })} />{r.hint && <div className="text-xs text-ink-500">{r.hint}</div>}</Td>
                <Td><input aria-label="Màu" value={r.color} onChange={(e) => setRow(r.key, { color: e.target.value })} /></Td>
                <Td><input className="w-20" aria-label="Size" value={r.size} onChange={(e) => setRow(r.key, { size: e.target.value.toUpperCase() })} /></Td>
                <Td><input className="w-28" inputMode="numeric" aria-label="Giá vốn riêng" value={r.cost} onChange={(e) => setRow(r.key, { cost: onlyDigits(e.target.value) })} placeholder="Theo bảng giá" /></Td>
                <Td><select aria-label="Trạng thái SKU" value={r.lifecycle} onChange={(e) => setRow(r.key, { lifecycle: e.target.value })}>{LIFECYCLES.map((x) => <option key={x}>{x}</option>)}</select></Td>
                <Td>{!r.saved && <button type="button" className="rounded p-1 text-rose-600 hover:bg-rose-50" aria-label="Bỏ dòng chưa lưu" onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}><Trash2 className="h-4 w-4" /></button>}</Td>
              </tr>
            ))}
          </Table>
        </div>
        {payload.length > 200 && <Notice tone="warning">Mỗi lần lưu tối đa 200 SKU.</Notice>}
        <p className="text-xs text-ink-500">SKU được thêm vào Dữ liệu gốc (không tạo danh mục thứ hai) và không bị xóa ở đây. Đổi giá không sửa giá đã chụp trên đơn mẫu cũ.</p>
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

export default function Products() {
  const canWrite = useMkWrite()
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [search, setSearch] = useKept('search', '')
  const [q, setQ] = useState(() => search.trim())
  const [lifecycle, setLifecycle] = useKept('lifecycle', '')
  const [page, setPage] = useKept('page', 1)
  const [open, setOpen] = useState<Set<string>>(new Set())
  const [form, setForm] = useState<{ family: Family | null } | null>(null)
  useEffect(() => { const t = window.setTimeout(() => { if (search.trim() !== q) { setQ(search.trim()); setPage(1) } }, 300); return () => window.clearTimeout(t) }, [search, q, setPage])
  const list = useQuery({ queryKey: ['marketing', 'products', q, lifecycle], queryFn: () => get<{ items: Family[]; note: string }>('/marketing/products', { q, lifecycle }) })
  const items = list.data?.items ?? []
  const [pageSize, setPageSize] = usePageSize()
  const pages = Math.max(1, Math.ceil(items.length / pageSize))
  const current = Math.min(page, pages)
  function edit(code: string) { void get<{ items: Family[] }>('/marketing/products', { q: code }).then((r) => setForm({ family: r.items.find((x) => x.code === code) ?? null })) }
  return (
    <>
      <PageHeader title="Sản phẩm & SKU gửi mẫu" subtitle="Mã sản phẩm cha và các SKU con theo màu / size, dùng cho đơn hàng mẫu." actions={canWrite ? <Button onClick={() => setForm({ family: null })}><Plus className="h-4 w-4" />Tạo mã sản phẩm</Button> : undefined} />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNote />}
        <Flash items={flash.items} />
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="field block"><span>Tìm mã sản phẩm, SKU, màu, size</span><div className="relative"><Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden /><input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} /></div></label>
          <label className="field block"><span>Trạng thái SKU</span><select value={lifecycle} onChange={(e) => { setLifecycle(e.target.value); setPage(1) }}><option value="">Tất cả</option>{LIFECYCLES.map((x) => <option key={x}>{x}</option>)}</select></label>
        </div>
        {list.isLoading && <Spinner />}
        <ErrorBox error={list.error} onRetry={() => list.refetch()} />
        {!list.isLoading && items.length === 0 && <Empty>Chưa có sản phẩm phù hợp.</Empty>}
        {items.slice((current - 1) * pageSize, current * pageSize).map((p) => {
          const isOpen = open.has(p.code)
          return (
            <Card key={p.product_id} padded={false}>
              <div className="flex flex-wrap items-center justify-between gap-2 p-3">
                <button className="flex items-center gap-2 text-left" aria-expanded={isOpen} onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(p.code)) n.delete(p.code); else n.add(p.code); return n })}>
                  {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}<span><strong>{p.code}</strong> · {p.name}<span className="block text-xs text-ink-500">{p.colors.length} màu · {p.sizes.length} size · {fmtNum(p.variants.length)} SKU</span></span>
                </button>
                {canWrite && <Button size="sm" variant="secondary" onClick={() => edit(p.code)}><Pencil className="h-3.5 w-3.5" />Quản lý SKU</Button>}
              </div>
              {isOpen && (
                <Table head={[{ label: 'SKU' }, { label: 'Màu' }, { label: 'Size' }, { label: 'Giá vốn gửi mẫu', right: true }, { label: 'Trạng thái' }]}>
                  {p.variants.map((v) => <tr key={v.sku_code}><Td><Copyable value={v.sku_code} label="mã SKU">{v.sku_code}</Copyable></Td><Td>{v.color || v.variation || '—'}</Td><Td>{v.size || '—'}</Td><Td right>{v.unit_cost == null ? <Badge tone="amber">Chưa có giá</Badge> : fmtNum(v.unit_cost)}<div className="text-xs text-ink-500">{ORIGIN[v.cost_origin] ?? ''}</div></Td><Td>{v.lifecycle || '—'}</Td></tr>)}
                </Table>
              )}
            </Card>
          )
        })}
        {items.length > 10 && <Card padded={false}><Pagination page={current} pageSize={pageSize} total={items.length} unit="mã sản phẩm" onPage={setPage} onPageSize={(n) => { setPageSize(n); setPage(1) }} /></Card>}
        {list.data && <Notice tone="info">{list.data.note}</Notice>}
      </div>
      {form && <FamilyModal family={form.family} onClose={() => setForm(null)} onSaved={(m) => { setForm(null); flash.ok(m); invalidate() }} />}
    </>
  )
}
