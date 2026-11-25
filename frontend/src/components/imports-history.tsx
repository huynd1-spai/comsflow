import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Spinner, Table, Td } from './ui'
import { del, get, post } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { DATA_QUERY_KEYS, type ImportList, type ImportRecordRow } from './imports-types'

interface DeleteResult { alreadyDeleted: boolean; rows_deleted?: number; storage_deleted: boolean }

const fmtDateTime = (iso: string) => {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' })
}

export default function ImportHistory() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['imports', 'list'], queryFn: () => get<ImportList>('/imports') })
  const [target, setTarget] = useState<ImportRecordRow | null>(null)
  const [confirm, setConfirm] = useState('')
  const [result, setResult] = useState<(DeleteResult & { filename: string; id: string }) | null>(null)

  const refresh = () => { for (const k of DATA_QUERY_KEYS) void qc.invalidateQueries({ queryKey: [k] }) }

  const delM = useMutation({
    mutationFn: (r: ImportRecordRow) => del<DeleteResult>(`/imports/${r.id}`, { confirm }),
    onSuccess: (d, r) => { setResult({ ...d, filename: r.filename, id: r.id }); setTarget(null); setConfirm(''); refresh() },
  })
  const retryM = useMutation({
    mutationFn: (id: string) => post<{ storage_deleted: boolean }>(`/imports/deletions/${id}/retry-cleanup`),
    onSuccess: (d, id) => { setResult((r) => (r && r.id === id ? { ...r, storage_deleted: d.storage_deleted } : r)); refresh() },
  })

  const pending = q.data?.pending_storage_cleanup ?? []
  const closeModal = () => { setTarget(null); setConfirm(''); delM.reset() }

  return (
    <Card title="Các file đã nhập" padded={false}>
      <div className="space-y-3 p-4 pb-0 empty:hidden">
        {result && (
          <Notice tone={result.storage_deleted ? 'success' : 'warning'}>
            {result.alreadyDeleted ? <>File “{result.filename}” đã được xóa từ trước.</> : <>Đã xóa “{result.filename}”: gỡ <b className="num">{fmtNum(result.rows_deleted ?? 0)}</b> dòng dữ liệu còn thuộc file này.</>}{' '}
            {result.storage_deleted ? 'File gốc đã được xóa khỏi kho lưu trữ.' : 'File gốc CHƯA xóa khỏi kho lưu trữ (đang chờ dọn dẹp).'}
            {!result.storage_deleted && <Button size="sm" variant="secondary" className="ml-2" loading={retryM.isPending} onClick={() => retryM.mutate(result.id)}>Thử dọn lại</Button>}
          </Notice>
        )}
        {pending.length > 0 && (
          <Notice tone="warning">
            Có {pending.length} file gốc đã xóa dữ liệu nhưng chưa dọn khỏi kho lưu trữ.
            <ul className="mt-1 space-y-1">
              {pending.map((id) => (
                <li key={id} className="flex flex-wrap items-center gap-2"><code className="text-xs">{id}</code>
                  <Button size="sm" variant="secondary" loading={retryM.isPending && retryM.variables === id} onClick={() => retryM.mutate(id)}>Thử dọn lại</Button></li>
              ))}
            </ul>
          </Notice>
        )}
        <ErrorBox error={retryM.error} />
      </div>
      {q.isLoading && <div className="px-4"><Spinner /></div>}
      <div className="px-4"><ErrorBox error={q.error} onRetry={() => q.refetch()} /></div>
      {q.data && q.data.imports.length === 0 && <div className="p-4"><Empty>Chưa có file nào được nhập.</Empty></div>}
      {q.data && q.data.imports.length > 0 && (
        <Table head={[{ label: 'Loại' }, { label: 'File' }, { label: 'Kỳ' }, { label: 'Tổng dòng', right: true }, { label: 'Mới', right: true }, { label: 'Cập nhật', right: true }, { label: 'Nhập lúc' }, { label: 'File gốc' }, { label: '' }]}>
          {q.data.imports.map((r) => (
            <tr key={r.id}>
              <Td className="whitespace-nowrap">{r.label}</Td>
              <Td className="max-w-[16rem] break-all">{r.filename}{r.warnings.length > 0 && <div className="mt-0.5"><Badge tone="amber">{r.warnings.length} cảnh báo</Badge></div>}</Td>
              <Td className="whitespace-nowrap">{r.period_start && r.period_end ? `${fmtDate(r.period_start)} → ${fmtDate(r.period_end)}` : '—'}</Td>
              <Td right>{fmtNum(r.rows_total)}</Td><Td right>{fmtNum(r.rows_new)}</Td><Td right>{fmtNum(r.rows_updated)}</Td>
              <Td className="whitespace-nowrap">{fmtDateTime(r.created_at)}</Td>
              <Td>{r.has_source_file ? <Badge tone="green">Còn</Badge> : <Badge tone="gray">Không có</Badge>}</Td>
              <Td><Button size="sm" variant="ghost" aria-label={`Xóa file ${r.filename}`} onClick={() => { setTarget(r); setConfirm(''); delM.reset() }}><Trash2 className="h-4 w-4 text-rose-600" />Xóa</Button></Td>
            </tr>
          ))}
        </Table>
      )}

      <Modal open={!!target} onClose={closeModal} title="Xóa file đã nhập"
        footer={<><Button variant="ghost" onClick={closeModal}>Hủy</Button>
          <Button variant="danger" disabled={confirm !== 'XOA' || !target} loading={delM.isPending} onClick={() => target && delM.mutate(target)}>Xóa file</Button></>}>
        {target && (
          <div className="space-y-3 text-sm">
            <p>Bạn sắp xóa <b className="break-all">{target.filename}</b> ({target.label}, {fmtNum(target.rows_total)} dòng).</p>
            <div className="rounded-lg bg-ink-50 p-3">
              <div className="font-medium">Sẽ bị xóa</div>
              <ul className="list-disc pl-5 text-ink-700"><li>Các dòng dữ liệu hiện còn thuộc về file này (dòng đã được file nhập sau ghi đè thì được giữ lại).</li><li>File gốc đã lưu trong kho lưu trữ.</li></ul>
              <div className="mt-2 font-medium">Được giữ nguyên</div>
              <ul className="list-disc pl-5 text-ink-700"><li>Báo cáo đã lưu (bản chụp cố định), giá vốn nhập tay, chi phí và dữ liệu khác.</li></ul>
            </div>
            <Field label="Gõ XOA để xác nhận"><input value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" placeholder="XOA" /></Field>
            <ErrorBox error={delM.error} />
          </div>
        )}
      </Modal>
    </Card>
  )
}
