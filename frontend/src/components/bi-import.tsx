import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Download, FileUp } from 'lucide-react'
import { useRef, useState } from 'react'
import { Badge, Button, Empty, ErrorBox, Field, Notice, Table, Td } from './ui'
import { downloadFile, type ImportPreview } from './bi-model'
import { upload } from '../lib/api'

const ENTITIES: [string, string][] = [['products', 'Sản phẩm & SKU'], ['partners', 'Đối tác'], ['shops', 'Kênh bán / Shop'], ['warehouses', 'Kho & vị trí']]
const ACTION: Record<string, { label: string; tone: 'green' | 'blue' | 'gray' | 'red' }> = {
  create: { label: 'Tạo mới', tone: 'green' }, update: { label: 'Cập nhật', tone: 'blue' }, unchanged: { label: 'Không đổi', tone: 'gray' }, error: { label: 'Lỗi', tone: 'red' },
}

/** Preview -> confirm wizard for Master Data files. Upserts by code, never deletes, blank cells never overwrite. */
export function ImportWizard() {
  const qc = useQueryClient()
  const [entity, setEntity] = useState('products')
  const [file, setFile] = useState<File | null>(null)
  const [skip, setSkip] = useState(false)
  const [done, setDone] = useState<{ applied: Record<string, number>; skipped_rows: number } | null>(null)
  const [dlError, setDlError] = useState<unknown>(null)
  const input = useRef<HTMLInputElement>(null)

  const preview = useMutation({
    mutationFn: (f: File) => { const fd = new FormData(); fd.append('file', f); return upload<ImportPreview>(`/bi/import/${entity}/preview`, fd) },
    onSuccess: () => setDone(null),
  })
  const commit = useMutation({
    mutationFn: () => {
      const fd = new FormData()
      fd.append('file', file!); fd.append('digest', preview.data!.digest); fd.append('skip_errors', skip ? 'true' : 'false')
      return upload<{ applied: Record<string, number>; skipped_rows: number }>(`/bi/import/${entity}/commit`, fd)
    },
    onSuccess: (r) => { setDone(r); preview.reset(); setFile(null); if (input.current) input.current.value = ''; void qc.invalidateQueries({ queryKey: ['master'] }); void qc.invalidateQueries({ queryKey: ['bi'] }) },
  })
  const p = preview.data
  const changes = p ? p.counts.create + p.counts.update : 0
  const blocked = !!p && p.counts.error > 0 && !skip
  const reset = () => { preview.reset(); commit.reset(); setDone(null) }

  return (
    <div className="space-y-4">
      <Notice tone="info">
        Chỉ nhập được dữ liệu gốc (Master Data) từ file CSV hoặc Excel. Hệ thống <strong>chỉ tạo mới và cập nhật theo mã, không bao giờ xóa</strong>; ô để trống không ghi đè giá trị hiện có. Bạn luôn xem trước kết quả và lỗi từng dòng trước khi xác nhận.
      </Notice>
      <div className="grid gap-3 sm:grid-cols-[14rem_1fr_auto] sm:items-end">
        <Field label="Loại dữ liệu">
          <select value={entity} onChange={(e) => { setEntity(e.target.value); setFile(null); reset(); if (input.current) input.current.value = '' }}>
            {ENTITIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </Field>
        <Field label="File (.csv hoặc .xlsx, tối đa 40 MiB)"><input ref={input} type="file" accept=".csv,.txt,.xlsx,.xlsm" onChange={(e) => { setFile(e.target.files?.[0] ?? null); reset() }} /></Field>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={async () => { setDlError(null); try { await downloadFile(`/bi/import/${entity}/template`, {}, `mau-nhap-${entity}.csv`) } catch (e) { setDlError(e) } }}><Download className="h-4 w-4" />File mẫu</Button>
          <Button disabled={!file} loading={preview.isPending} onClick={() => file && preview.mutate(file)}><FileUp className="h-4 w-4" />Xem trước</Button>
        </div>
      </div>
      <ErrorBox error={preview.error ?? commit.error ?? dlError} />
      {done && <Notice tone="success">Đã nhập xong: {Object.entries(done.applied).filter(([, v]) => v > 0).map(([k, v]) => `${LABEL[k] ?? k} ${v}`).join(', ') || 'không có thay đổi'}.{done.skipped_rows > 0 && ` Bỏ qua ${done.skipped_rows} dòng lỗi.`} Thao tác đã được ghi vào Audit log.</Notice>}

      {p && (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2 text-sm" aria-label="Kết quả xem trước">
            <Badge tone="gray">{p.rows} dòng dữ liệu</Badge><Badge tone="green">{p.counts.create} tạo mới</Badge><Badge tone="blue">{p.counts.update} cập nhật</Badge>
            <Badge tone="gray">{p.counts.unchanged} không đổi</Badge>{p.counts.error > 0 && <Badge tone="red">{p.counts.error} dòng lỗi</Badge>}
          </div>
          {p.ignored_columns.length > 0 && <Notice tone="warning">Các cột không nhận diện được và bị bỏ qua: {p.ignored_columns.join(', ')}.</Notice>}
          {p.errors.length > 0 && (
            <div>
              <h4 className="mb-1 text-sm font-semibold text-rose-700">Lỗi theo dòng (số dòng tính cả dòng tiêu đề)</h4>
              <Table head={[{ label: 'Dòng', right: true }, { label: 'Cột' }, { label: 'Vấn đề' }]}>
                {p.errors.map((e, i) => <tr key={i}><Td right>{e.row}</Td><Td>{e.field}</Td><Td>{e.message}</Td></tr>)}
              </Table>
              {p.errors_truncated > 0 && <p className="mt-1 text-xs text-ink-500">… và {p.errors_truncated} lỗi nữa.</p>}
            </div>
          )}
          {p.items.length === 0 ? <Empty>File không có dòng hợp lệ nào.</Empty> : (
            <Table className="max-h-80 overflow-y-auto" head={[{ label: 'Mã' }, { label: 'Dòng', right: true }, { label: 'Kết quả' }, { label: 'Thay đổi' }]}>
              {p.items.map((i) => {
                const a = ACTION[i.action]
                const extra = [i.skus_new ? `+${i.skus_new} SKU` : '', i.skus_updated ? `${i.skus_updated} SKU cập nhật` : '', i.locations_new ? `+${i.locations_new} vị trí` : ''].filter(Boolean)
                return <tr key={`${i.code}-${i.row}`}><Td>{i.code}</Td><Td right>{i.row}</Td><Td><Badge tone={a.tone}>{a.label}</Badge></Td><Td className="text-xs">{[...i.changed, ...extra].join(', ') || i.message || '—'}</Td></tr>
              })}
            </Table>
          )}
          {p.items_truncated > 0 && <p className="text-xs text-ink-500">Chỉ hiển thị 500 mã đầu; toàn bộ file vẫn được xử lý khi xác nhận.</p>}
          {p.counts.error > 0 && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={skip} onChange={(e) => setSkip(e.target.checked)} />Bỏ qua các dòng lỗi và nhập phần còn lại</label>}
          <div className="flex flex-wrap items-center gap-2">
            <Button disabled={changes === 0 || blocked} loading={commit.isPending} onClick={() => commit.mutate()}>Xác nhận nhập {changes} mã</Button>
            <Button variant="secondary" onClick={reset}>Hủy</Button>
            {blocked && <span className="text-xs text-rose-700">Còn dòng lỗi: sửa file rồi xem trước lại, hoặc chọn bỏ qua dòng lỗi.</span>}
          </div>
        </div>
      )}
    </div>
  )
}

const LABEL: Record<string, string> = { created: 'tạo mới', updated: 'cập nhật', skus_created: 'SKU mới', skus_updated: 'SKU cập nhật', locations_created: 'vị trí kho mới' }
