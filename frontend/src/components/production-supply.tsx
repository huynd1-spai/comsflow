// "Preview, check, confirm" dialogs that feed the reorder suggestion: update stock from the stock-count file and import
// the planner file.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { post, upload } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { newId } from './production-model'
import { usePermissions } from './production-parts'
import { Button, ErrorBox, Field, Modal, Notice, Spinner, Table, Td } from './ui'

interface StockPreview {
  id: string; filename: string; errors: string[]; warnings: string[]; count: number; read_rows: number; fetched_at: string; mapping: Record<string, string>
  rows: { id: number | null; sku: string; color: string; size: string; stock: number; previous: number | null; date: string; action: 'update' | 'create' | 'older' | 'unknown' }[]
}
const STOCK_ACTION = { update: 'Cập nhật', create: 'Tạo SKU mới', older: 'Bỏ qua: tồn cũ hơn', unknown: 'Bỏ qua: chưa có SKU' }

/** ``ids`` limits the update to those SKUs (required for planners); null = the whole file (administrators only). */
export function StockImportModal({ ids, onClose, onDone }: { ids: number[] | null; onClose: () => void; onDone: (msg: string) => void }) {
  const qc = useQueryClient()
  const perms = usePermissions()
  const [file, setFile] = useState<File | null>(null)
  const [blankZero, setBlankZero] = useState(true)
  const [createMissing, setCreateMissing] = useState(false)
  const preview = useMutation({
    mutationFn: () => {
      const form = new FormData()
      form.append('file', file!)
      form.append('blank_as_zero', String(blankZero))
      form.append('create_missing', String(createMissing))
      if (ids) form.append('ids', JSON.stringify(ids))
      return upload<StockPreview>('/production/stock/preview', form)
    },
  })
  const confirm = useMutation({
    mutationFn: (id: string) => post<{ count: number }>(`/production/stock/${id}/confirm`),
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['production'] }); onDone(`Đã cập nhật tồn của ${r.count} SKU từ file.`) },
  })
  const p = preview.data
  return (
    <Modal open wide title="Cập nhật tồn kho từ file kiểm kho" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!p || !!p.errors.length || !p.count} loading={confirm.isPending} onClick={() => p && confirm.mutate(p.id)}>Xác nhận cập nhật tồn{p ? ` (${p.count} SKU)` : ''}</Button></>}>
      <div className="space-y-3 text-sm">
        <Notice tone="info">Tải lên bản xuất CSV/XLSX của bảng tồn kho (ứng dụng chưa kết nối trực tiếp Lark Base). Cần cột <b>mã sản phẩm, màu, ngày kiểm</b> và các cột <b>S, M, L, XL</b>. Mỗi mã–màu chỉ lấy <b>ngày kiểm mới nhất</b>; tồn mới <b>thay thế</b> tồn cũ. Doanh số, vòng đời và hàng đang về giữ nguyên.</Notice>
        <p>{ids ? `Phạm vi: ${ids.length} SKU đã chọn hoặc đang xem.` : 'Phạm vi: toàn bộ file (quản trị viên).'}</p>
        <Field label="File tồn kho"><input type="file" accept=".csv,.xlsx" onChange={(e) => { setFile(e.target.files?.[0] ?? null); preview.reset() }} /></Field>
        <div className="flex flex-wrap gap-4">
          <label className="flex items-center gap-2"><input type="checkbox" checked={blankZero} onChange={(e) => { setBlankZero(e.target.checked); preview.reset() }} />Ô size trống = 0</label>
          {perms.admin && <label className="flex items-center gap-2"><input type="checkbox" checked={createMissing} onChange={(e) => { setCreateMissing(e.target.checked); preview.reset() }} />Tạo SKU còn thiếu (trạng thái "Mở bán")</label>}
          <Button size="sm" variant="secondary" disabled={!file} loading={preview.isPending} onClick={() => preview.mutate()}>Đọc file & xem trước</Button>
        </div>
        <ErrorBox error={preview.error} /><ErrorBox error={confirm.error} />
        {p && (
          <>
            {p.warnings.map((w) => <Notice key={w} tone="warning">{w}</Notice>)}
            {p.errors.slice(0, 30).map((e) => <Notice key={e} tone="danger">{e}</Notice>)}
            <p className="text-ink-500">{p.filename} · đọc {p.read_rows} dòng · cột: {Object.entries(p.mapping).map(([k, v]) => `${k}=${v}`).join(', ')} · xem trước có hiệu lực 15 phút.</p>
            <Table head={[{ label: 'Mã · màu' }, { label: 'Size' }, { label: 'Hiện tại', right: true }, { label: 'Tồn trong file', right: true }, { label: 'Ngày kiểm' }, { label: 'Xử lý' }]}>
              {p.rows.slice(0, 200).map((r) => <tr key={`${r.sku}-${r.color}-${r.size}`}><Td><b>{r.sku}</b> · {r.color}</Td><Td>{r.size}</Td><Td right>{r.previous == null ? 'Chưa nhập' : fmtNum(r.previous)}</Td><Td right className="font-semibold">{fmtNum(r.stock)}</Td><Td>{fmtDate(r.date)}</Td><Td>{STOCK_ACTION[r.action]}</Td></tr>)}
            </Table>
            {p.rows.length > 200 && <p>Hiển thị 200/{p.rows.length} dòng; xác nhận áp dụng toàn bộ.</p>}
          </>
        )}
      </div>
    </Modal>
  )
}

interface PlannerPreview { id: string; errors: string[]; count: number }
export function PlannerImportModal({ onClose, onDone }: { onClose: () => void; onDone: (msg: string) => void }) {
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [key, setKey] = useState(newId)
  const preview = useMutation({ mutationFn: () => { const form = new FormData(); form.append('file', file!); return upload<PlannerPreview>('/production/planner/preview', form) } })
  const confirm = useMutation({
    mutationFn: (id: string) => post<{ count: number }>(`/production/planner/${id}/confirm`),
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['production'] }); onDone(`Đã nhập ${r.count} SKU mới từ file kế hoạch.`) },
  })
  const p = preview.data
  return (
    <Modal open title="Nhập file kế hoạch (thêm SKU mới)" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!p || !!p.errors.length} loading={confirm.isPending} onClick={() => p && confirm.mutate(p.id)}>Xác nhận ghi {p?.count ?? 0} SKU</Button></>}>
      <div className="space-y-3 text-sm">
        <p>Các cột: <code className="break-all text-xs">ma_sp, mau, size, ban_ngay_1, ban_ngay_2, ton_hien_tai, hang_dang_ve, trang_thai_san_pham, ngay_bat_thuong, tb_chuan_thu_cong, sl_test</code>. Tồn để trống nghĩa là chưa nhập (khác 0). Thiếu size bị báo lỗi. File <b>không ghi đè</b> SKU đã có.</p>
        <Field label="File CSV / XLSX"><input key={key} type="file" accept=".csv,.xlsx" onChange={(e) => { setFile(e.target.files?.[0] ?? null); preview.reset() }} /></Field>
        <div className="flex gap-2"><Button size="sm" variant="secondary" disabled={!file} loading={preview.isPending} onClick={() => preview.mutate()}>Xem trước</Button>
          {file && <Button size="sm" variant="ghost" onClick={() => { setFile(null); setKey(newId()); preview.reset() }}>Chọn lại</Button>}</div>
        {preview.isPending && <Spinner />}
        <ErrorBox error={preview.error} /><ErrorBox error={confirm.error} />
        {p && (p.errors.length ? <Notice tone="danger"><ul className="list-disc pl-4">{p.errors.slice(0, 30).map((e) => <li key={e}>{e}</li>)}</ul></Notice> : <Notice tone="success">Hợp lệ: {p.count} SKU mới.</Notice>)}
      </div>
    </Modal>
  )
}
