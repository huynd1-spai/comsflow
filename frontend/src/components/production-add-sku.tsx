// "Thêm mã, màu và nhiều size": creates SKUs in the production catalogue. Used by the forecast page, by "SKU & ảnh",
// and by the order editor's "Thêm sản phẩm mới" shortcut.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { post } from '../lib/api'
import { SIZES } from './production-model'
import { Button, ErrorBox, Field, Modal, Notice } from './ui'

export function AddSkuModal({ onClose, onSaved }: { onClose: () => void; onSaved: (m: string, made?: { code: string; colors: string[] }) => void }) {
  const qc = useQueryClient()
  const [mode, setMode] = useState<'new' | 'append'>('new')
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [colors, setColors] = useState('')
  const [sizes, setSizes] = useState<string[]>(['S', 'M', 'L'])
  const [goods, setGoods] = useState('')
  const list = colors.split('\n').map((c) => c.trim()).filter(Boolean)
  const save = useMutation({
    mutationFn: () => post<{ created: number; skipped: number }>('/production/catalogue', { mode, product_code: code, name, colors: list, sizes, goods_type: mode === 'new' ? goods || null : null }),
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['production'] }); onSaved(`Đã tạo ${r.created} SKU${r.skipped ? `, giữ nguyên ${r.skipped} SKU đã có` : ''}.`, { code: code.trim().toUpperCase(), colors: list }) },
  })
  return (
    <Modal open title="Thêm mã, màu và nhiều size" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!code.trim() || !list.length || !sizes.length} loading={save.isPending} onClick={() => save.mutate()}>Tạo {list.length * sizes.length} SKU</Button></>}>
      <div className="space-y-3">
        <div className="flex gap-4 text-sm"><label className="flex items-center gap-2"><input type="radio" checked={mode === 'new'} onChange={() => setMode('new')} />Mã mới</label><label className="flex items-center gap-2"><input type="radio" checked={mode === 'append'} onChange={() => setMode('append')} />Thêm SKU con cho mã đã có</label></div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Mã sản phẩm"><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="MIU66" maxLength={90} /></Field>
          {mode === 'new' && <Field label="Tên sản phẩm (nếu có)"><input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} /></Field>}
        </div>
        <Field label="Màu / phối màu — mỗi màu một dòng"><textarea rows={3} value={colors} onChange={(e) => setColors(e.target.value)} /></Field>
        <div className="flex gap-4 text-sm">{SIZES.map((s) => <label key={s} className="flex items-center gap-1"><input type="checkbox" checked={sizes.includes(s)} onChange={(e) => setSizes(e.target.checked ? [...sizes, s] : sizes.filter((x) => x !== s))} />{s}</label>)}</div>
        {mode === 'new' && <Field label="Loại hàng mặc định"><select value={goods} onChange={(e) => setGoods(e.target.value)}><option value="">Chưa xác định</option><option>In</option><option>Trơn</option></select></Field>}
        <Notice tone="info">SKU mới: "Mở bán", chưa nhập tồn. Hãy nhập tồn và tự chọn vòng đời trước khi dự báo.</Notice>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
