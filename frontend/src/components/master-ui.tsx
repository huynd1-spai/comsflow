import { useAuth } from '../context/AuthContext'
import { Badge, Notice } from './ui'
export { ConfirmDialog } from './ui'
import type { MasterStatus } from './master-model'

/** Only roles with `can.master_write` may create/edit/delete Master Data (server enforces it as well). */
export function useMasterWrite(): boolean {
  return !!useAuth().workspace?.can.master_write
}

export function ReadOnlyNotice() {
  return <Notice tone="info">Bạn chỉ có quyền xem.</Notice>
}

export function StatusBadge({ status }: { status: MasterStatus }) {
  return <span className="whitespace-nowrap">{status === 'active' ? <Badge tone="green">Đang dùng</Badge> : <Badge tone="gray">Ngừng dùng</Badge>}</span>
}

export function StatusSelect({ value, onChange, label = 'Trạng thái' }: { value: MasterStatus; onChange: (v: MasterStatus) => void; label?: string }) {
  return (
    <label className="field block">
      <span>{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value as MasterStatus)}>
        <option value="active">Đang dùng</option>
        <option value="inactive">Ngừng dùng</option>
      </select>
    </label>
  )
}

/** 409 on delete (record used elsewhere): hint to deactivate instead. */
export function InUseHint({ error }: { error: unknown }) {
  const status = (error as { status?: number } | null)?.status
  if (status !== 409) return null
  return <Notice tone="warning">Bạn có thể bấm <strong>Sửa</strong> rồi đặt trạng thái <strong>Ngừng dùng</strong> thay vì xóa; dữ liệu cũ vẫn được giữ nguyên.</Notice>
}
