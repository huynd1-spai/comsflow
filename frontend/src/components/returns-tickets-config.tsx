// "Lý do & phân loại hậu mãi": categories and reasons. Names are unique per kind; a used item is retired (never deleted) so old
// tickets keep their label, filters and history; an unused one can be removed.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, RotateCcw, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { del, get, post, put } from '../lib/api'
import { useReturnsAccess } from './returns-parts'
import { BASE, KIND_LABEL, type ConfigItem, type ConfigList, type Kind } from './returns-tickets-model'
import { Badge, Button, Empty, ErrorBox, Field, Modal, Spinner, toast, useConfirm } from './ui'

export function TicketConfigDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { canManage } = useReturnsAccess()
  const [ask, dialog] = useConfirm()
  const [kind, setKind] = useState<Kind>('category')
  const [showInactive, setShowInactive] = useState(false)
  const [edit, setEdit] = useState<ConfigItem | null>(null)
  const [name, setName] = useState('')
  const [order, setOrder] = useState('')
  const q = useQuery({ queryKey: ['returns', 'tickets', 'config'], queryFn: () => get<ConfigList>(`${BASE}/config`), staleTime: 0 })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['returns', 'tickets'] }) }
  const reset = () => { setEdit(null); setName(''); setOrder('') }
  const list = (q.data?.items ?? []).filter((i) => i.kind === kind && (showInactive || i.active))

  const save = useMutation({
    mutationFn: () => {
      const sort_order = order.trim() === '' ? undefined : Number(order)
      return edit ? put(`${BASE}/config/items/${edit.id}`, { revision: edit.revision, name, sort_order }) : post(`${BASE}/config/items`, { kind, name, sort_order })
    },
    onSuccess: () => { toast.success('Đã lưu cấu hình hậu mãi.'); reset(); refresh() },
  })
  const restore = useMutation({
    mutationFn: (i: ConfigItem) => put(`${BASE}/config/items/${i.id}`, { revision: i.revision, restore: true }),
    onSuccess: () => { toast.success('Đã khôi phục mục.'); refresh() },
  })
  const remove = useMutation({
    mutationFn: (i: ConfigItem) => del<{ deleted?: boolean; archived?: boolean }>(`${BASE}/config/items/${i.id}`, { revision: i.revision }),
    onSuccess: (r) => { toast.success(r.deleted ? 'Đã xóa mục chưa dùng.' : 'Đã ngừng dùng cho phiếu mới; phiếu cũ vẫn giữ lịch sử.'); if (edit) reset(); refresh() },
  })
  const busy = save.isPending || restore.isPending || remove.isPending
  const confirmRemove = (i: ConfigItem) => ask(i.used
    ? { title: `Ngừng dùng "${i.name}"?`, confirmLabel: 'Ngừng dùng', variant: 'danger', body: <>Đang có {i.used} phiếu dùng mục này. Mục sẽ không còn xuất hiện ở lựa chọn mới; phiếu cũ vẫn xem, lọc và sửa được. Có thể khôi phục sau.</>, onConfirm: () => remove.mutate(i) }
    : { title: `Xóa "${i.name}"?`, confirmLabel: 'Xóa mục', variant: 'danger', body: <>Mục chưa có phiếu nào dùng nên sẽ bị xóa hẳn.</>, onConfirm: () => remove.mutate(i) })

  return (
    <Modal open wide title="Lý do & phân loại hậu mãi" onClose={() => { if (!busy) onClose() }} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      <div className="space-y-4">
        <div role="tablist" aria-label="Loại mục" className="flex flex-wrap gap-2">
          {(Object.keys(KIND_LABEL) as Kind[]).map((k) => (
            <Button key={k} type="button" role="tab" aria-selected={kind === k} variant="secondary" onClick={() => { setKind(k); reset() }}>{KIND_LABEL[k]}</Button>
          ))}
        </div>
        <p className="text-sm text-ink-500">Mục chưa sử dụng có thể xóa. Mục đã có phiếu sẽ ngừng xuất hiện ở lựa chọn mới; vẫn lọc và xem được phiếu cũ.{!canManage && ' Chỉ owner, admin và manager chỉnh sửa được danh mục.'}</p>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="!h-4 !w-4 !min-h-0" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />Hiện cả mục đã ngừng dùng</label>

        {q.isLoading && <Spinner variant="lines" />}
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
        {q.data && !list.length && <Empty>Chưa có mục nào.{canManage ? ' Thêm mục mới ở bên dưới.' : ''}</Empty>}
        <ul className="divide-y divide-ink-100 rounded-lg border border-ink-100">
          {list.map((i) => (
            <li key={i.id} className="flex flex-wrap items-center gap-2 px-3 py-2">
              <div className="min-w-0 flex-1">
                <div className="break-words font-medium text-ink-900">{i.name} {!i.active && <Badge tone="gray" icon={false}>Đã ngừng dùng</Badge>}</div>
                <div className="text-xs text-ink-500">{i.used} phiếu đang dùng · thứ tự {i.sort_order}</div>
              </div>
              {canManage && (
                <div className="flex items-center gap-1">
                  <Button type="button" size="sm" variant="ghost" aria-label={`Sửa ${i.name}`} disabled={busy} onClick={() => { setEdit(i); setName(i.name); setOrder(String(i.sort_order)) }}><Pencil className="h-4 w-4" /></Button>
                  {!i.active && <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={() => restore.mutate(i)}><RotateCcw className="h-4 w-4" />Khôi phục</Button>}
                  {i.active && <Button type="button" size="sm" variant="ghost" aria-label={`${i.used ? 'Ngừng dùng' : 'Xóa'} ${i.name}`} title={i.used ? 'Ngừng dùng trên phiếu mới' : 'Xóa mục chưa dùng'} disabled={busy} onClick={() => confirmRemove(i)}><Trash2 className="h-4 w-4" /></Button>}
                </div>
              )}
            </li>
          ))}
        </ul>
        <ErrorBox error={restore.error ?? remove.error} />

        {canManage && (
          <form className="space-y-3 rounded-lg border border-ink-100 bg-subtle p-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
            <h3 className="text-sm font-semibold text-ink-900">{edit ? 'Sửa' : 'Thêm'} {KIND_LABEL[kind].toLowerCase()}</h3>
            <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
              <Field label="Tên mục *"><input value={name} onChange={(e) => setName(e.target.value)} maxLength={150} required disabled={busy} placeholder={kind === 'category' ? 'Ví dụ: Yêu cầu hoàn tiền' : 'Ví dụ: Lỗi đường may'} /></Field>
              <Field label="Thứ tự hiển thị"><input type="number" min={0} max={100000} step={1} value={order} onChange={(e) => setOrder(e.target.value)} disabled={busy} placeholder="Tự xếp sau mục hiện có" /></Field>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" loading={save.isPending}>Lưu mục</Button>
              {edit && <Button type="button" variant="secondary" disabled={busy} onClick={reset}>Thêm mục khác</Button>}
            </div>
            <ErrorBox error={save.error} />
          </form>
        )}
      </div>
      {dialog}
    </Modal>
  )
}
