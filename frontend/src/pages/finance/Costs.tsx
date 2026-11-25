import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Sparkles, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { StructureEditor } from '../../components/costs-structure-editor'
import { SAMPLE_MIU25, SAMPLE_MIU68, type StructureDto, type StructureRow, type UnitCostRow } from '../../components/costs-model'
import { del, get, put } from '../../lib/api'
import { fmtNum } from '../../lib/format'

type Tab = 'unit' | 'structure'
interface EditorTarget { parent_code: string; name: string; structure: StructureDto | null; locked: boolean }

export default function CostsPage() {
  const qc = useQueryClient()
  const [tab, setTab] = useState<Tab>('unit')
  const [flash, setFlash] = useState('')

  // Cost changes affect every P&L view, but never rewrite the price stored inside saved retail orders (AC-10).
  const refresh = () => { for (const k of ['costs', 'overview', 'pnl', 'alerts', 'tiktok', 'shopee', 'reports']) void qc.invalidateQueries({ queryKey: [k] }) }

  const tabBtn = (id: Tab, label: string) => (
    <button role="tab" aria-selected={tab === id} id={`ctab-${id}`} aria-controls={`cpanel-${id}`} onClick={() => setTab(id)}
      className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${tab === id ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}>{label}</button>
  )

  return (
    <>
      <PageHeader title="Giá vốn & SKU" subtitle="Giá vốn theo mã sản phẩm. Sửa bảng giá chỉ ảnh hưởng dữ liệu tính mới, đơn bán lẻ đã lưu giữ nguyên giá cũ." />
      {flash && <div className="mb-4"><Notice tone="success">{flash}</Notice></div>}
      <Card padded={false}>
        <div role="tablist" aria-label="Loại bảng giá vốn" className="flex overflow-x-auto border-b border-ink-100 px-2">
          {tabBtn('unit', 'Giá đơn')}{tabBtn('structure', 'Cấu trúc theo phân loại')}
        </div>
        {tab === 'unit'
          ? <div role="tabpanel" id="cpanel-unit" aria-labelledby="ctab-unit" className="p-4"><UnitCosts onChanged={(m) => { setFlash(m); refresh() }} /></div>
          : <div role="tabpanel" id="cpanel-structure" aria-labelledby="ctab-structure" className="p-4"><Structures onChanged={(m) => { setFlash(m); refresh() }} /></div>}
      </Card>
    </>
  )
}

// ---------------------------------------------------------------- flat per-shirt costs

function UnitCosts({ onChanged }: { onChanged: (msg: string) => void }) {
  const q = useQuery({ queryKey: ['costs', 'unit'], queryFn: () => get<UnitCostRow[]>('/costs/unit') })
  const [edit, setEdit] = useState<{ row: UnitCostRow; isNew: boolean } | null>(null)
  const [confirmDel, setConfirmDel] = useState<UnitCostRow | null>(null)
  const [key, setKey] = useState('')
  const [cost, setCost] = useState('')
  const [note, setNote] = useState('')

  const open = (row: UnitCostRow, isNew: boolean) => { setEdit({ row, isNew }); setKey(row.key); setCost(row.cost ? String(row.cost) : ''); setNote(row.note); save.reset() }
  const save = useMutation({
    mutationFn: () => put<UnitCostRow>('/costs/unit', { key: key.trim(), cost: Number(cost || 0), note: note.trim() }),
    onSuccess: (r) => { setEdit(null); onChanged(`Đã lưu giá vốn ${r.key}: ${fmtNum(r.cost)} ₫ / áo.`) },
  })
  const remove = useMutation({
    mutationFn: (r: UnitCostRow) => del(`/costs/unit/${encodeURIComponent(r.key)}`),
    onSuccess: (_x, r) => { setConfirmDel(null); onChanged(`Đã xóa giá vốn ${r.key}.`) },
  })

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-2xl text-sm text-ink-700">
          Bảng giá phẳng: <strong>giá vốn của MỘT áo</strong> theo mã sản phẩm (VD MIU88). Khi tên phân loại có "Combo 2 áo" hoặc "2 Áo", hệ thống tự nhân với số áo đọc được. Mã nào có <em>cấu trúc theo phân loại</em> thì cấu trúc được ưu tiên hơn giá đơn.
        </p>
        <Button onClick={() => open({ key: '', cost: 0, note: '' }, true)}><Plus className="h-4 w-4" />Thêm giá</Button>
      </div>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data && q.data.length === 0 && <Empty>Chưa có giá đơn nào. Bấm "Thêm giá" để nhập giá vốn một áo cho từng mã.</Empty>}
      {q.data && q.data.length > 0 && (
        <Table head={[{ label: 'Mã / khóa' }, { label: 'Giá vốn một áo (₫)', right: true }, { label: 'Ghi chú' }, { label: 'Thao tác', right: true }]}>
          {q.data.map((r) => (
            <tr key={r.key}>
              <Td className="font-medium">{r.key}</Td><Td right>{fmtNum(r.cost)}</Td><Td className="text-ink-500">{r.note || '—'}</Td>
              <Td right>
                <div className="flex justify-end gap-1">
                  <Button size="sm" variant="ghost" aria-label={`Sửa giá ${r.key}`} onClick={() => open(r, false)}><Pencil className="h-4 w-4" /></Button>
                  <Button size="sm" variant="ghost" aria-label={`Xóa giá ${r.key}`} onClick={() => { remove.reset(); setConfirmDel(r) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                </div>
              </Td>
            </tr>
          ))}
        </Table>
      )}

      <Modal
        open={!!edit} title={edit?.isNew ? 'Thêm giá vốn một áo' : `Sửa giá vốn ${edit?.row.key ?? ''}`} onClose={() => setEdit(null)}
        footer={<><Button variant="ghost" onClick={() => setEdit(null)}>Đóng</Button><Button loading={save.isPending} disabled={!key.trim() || cost === ''} onClick={() => save.mutate()}>Lưu</Button></>}
      >
        <div className="space-y-3">
          <ErrorBox error={save.error} />
          <Field label="Mã / khóa *" hint="VD: MIU88, MAN86. Không dùng dấu /."><input value={key} disabled={!edit?.isNew} maxLength={100} onChange={(e) => setKey(e.target.value)} /></Field>
          <Field label="Giá vốn MỘT áo (₫) *" hint="Giá của một cái áo, không phải của cả combo. Tối đa 100.000.000.">
            <input inputMode="numeric" value={cost} onChange={(e) => setCost(e.target.value.replace(/\D/g, ''))} />
          </Field>
          <Field label="Ghi chú"><input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        </div>
      </Modal>

      <Modal
        open={!!confirmDel} title={`Xóa giá vốn ${confirmDel?.key ?? ''}`} onClose={() => setConfirmDel(null)}
        footer={<><Button variant="ghost" onClick={() => setConfirmDel(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => confirmDel && remove.mutate(confirmDel)}>Xóa</Button></>}
      >
        <div className="space-y-3 text-sm">
          <p>Sau khi xóa, các dòng TikTok/Shopee dùng mã này sẽ báo thiếu giá vốn. Đơn bán lẻ đã lưu không bị ảnh hưởng.</p>
          <ErrorBox error={remove.error} />
        </div>
      </Modal>
    </div>
  )
}

// ---------------------------------------------------------------- structures

function Structures({ onChanged }: { onChanged: (msg: string) => void }) {
  const q = useQuery({ queryKey: ['costs', 'structures'], queryFn: () => get<StructureRow[]>('/costs/structures') })
  const [editor, setEditor] = useState<EditorTarget | null>(null)
  const [confirmDel, setConfirmDel] = useState<StructureRow | null>(null)
  const remove = useMutation({
    mutationFn: (r: StructureRow) => del(`/costs/structures/${encodeURIComponent(r.parent_code)}`),
    onSuccess: (_x, r) => { setConfirmDel(null); onChanged(`Đã xóa cấu trúc ${r.parent_code}.`) },
  })
  const rows = q.data ?? []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-2xl text-sm text-ink-700">
          Mỗi mã cha (MIU25, MIU68…) có danh sách phân loại bán: set, áo lẻ, quần lẻ, combo… Mỗi dòng hàng phải khớp <strong>đúng một</strong> phân loại, nếu không sẽ báo "cần kiểm tra" thay vì tự chọn giá.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => setEditor({ parent_code: 'MIU25', name: 'Bộ MIU25', structure: SAMPLE_MIU25, locked: false })}><Sparkles className="h-4 w-4" />Tạo mẫu MIU25</Button>
          <Button variant="secondary" onClick={() => setEditor({ parent_code: 'MIU68', name: 'Áo MIU68', structure: SAMPLE_MIU68, locked: false })}><Sparkles className="h-4 w-4" />Tạo mẫu MIU68</Button>
          <Button onClick={() => setEditor({ parent_code: '', name: '', structure: null, locked: false })}><Plus className="h-4 w-4" />Thêm cấu trúc</Button>
        </div>
      </div>
      <p className="text-xs text-ink-500">Mẫu MIU25: áo 49.000, quần 66.000, set = áo + quần (115.000). Mẫu MIU68: cộc tay 34.000/áo, dài tay 40.000/áo (giá một áo, nhân số áo trong tên SKU), tên cũ dùng 34.000/áo. Mẫu chỉ điền sẵn vào form; chưa lưu cho tới khi bạn bấm "Lưu cấu trúc".</p>

      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data && rows.length === 0 && <Empty>Chưa có cấu trúc nào. Hãy bấm "Tạo mẫu MIU25" hoặc "Thêm cấu trúc".</Empty>}
      {rows.length > 0 && (
        <Table head={[{ label: 'Mã cha' }, { label: 'Tên' }, { label: 'Phân loại' }, { label: 'Chính sách tên cũ' }, { label: 'Thao tác', right: true }]}>
          {rows.map((r) => (
            <tr key={r.parent_code}>
              <Td className="font-medium">{r.parent_code}</Td>
              <Td>{r.name || '—'}</Td>
              <Td><div className="flex flex-wrap gap-1">{r.structure.variants.map((v) => <Badge key={v.key} tone={v.quantity_mode === 'sku-shirts' ? 'blue' : 'gray'}>{v.key}</Badge>)}</div></Td>
              <Td>{r.structure.legacy_policy?.enabled ? <Badge tone="green">{fmtNum(r.structure.legacy_policy.price_per_shirt ?? 0)} ₫ / áo</Badge> : <span className="text-ink-500">Tắt</span>}</Td>
              <Td right>
                <div className="flex justify-end gap-1">
                  <Button size="sm" variant="ghost" aria-label={`Sửa cấu trúc ${r.parent_code}`} onClick={() => setEditor({ parent_code: r.parent_code, name: r.name, structure: r.structure, locked: true })}><Pencil className="h-4 w-4" /><span className="hidden sm:inline">Sửa</span></Button>
                  <Button size="sm" variant="ghost" aria-label={`Xóa cấu trúc ${r.parent_code}`} onClick={() => { remove.reset(); setConfirmDel(r) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                </div>
              </Td>
            </tr>
          ))}
        </Table>
      )}

      {editor && (
        <StructureEditor
          initial={editor} parentLocked={editor.locked} existingCodes={rows.map((r) => r.parent_code)} onClose={() => setEditor(null)}
          onSaved={() => { setEditor(null); onChanged('Đã lưu cấu trúc giá vốn.'); void q.refetch() }}
        />
      )}

      <Modal
        open={!!confirmDel} title={`Xóa cấu trúc ${confirmDel?.parent_code ?? ''}`} onClose={() => setConfirmDel(null)}
        footer={<><Button variant="ghost" onClick={() => setConfirmDel(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => confirmDel && remove.mutate(confirmDel)}>Xóa cấu trúc</Button></>}
      >
        <div className="space-y-3 text-sm">
          <p>Sau khi xóa, các dòng thuộc mã này quay về giá đơn (nếu có) hoặc báo thiếu giá vốn. Đơn bán lẻ đã lưu giữ nguyên giá đã lưu.</p>
          <ErrorBox error={remove.error} />
        </div>
      </Modal>
    </div>
  )
}
