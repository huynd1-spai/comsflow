import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Notice, Table, Td, Copyable } from './ui'
import { useAuth } from '../context/AuthContext'
import { get } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import {
  channelLabel, STATE_TONE, type CarrierOption, type CaseBrief, type MemberOption, type ReturnsConfig, type Warehouse,
} from './returns-model'

/** The server enforces the same rules: a warehouse account receives and inspects; the office reads; managers change things. */
export function useReturnsAccess() {
  const { workspace, me } = useAuth()
  const role = workspace?.role ?? ''
  const canWrite = !!workspace?.can.modules.returns.write
  const canManage = ['owner', 'admin', 'manager'].includes(role)
  const isOffice = canManage || role === 'accountant'
  return { canWrite, canManage, isOffice, userId: me?.id ?? '' }
}

export function OfficeOnly({ children }: { children: ReactNode }) {
  const { isOffice } = useReturnsAccess()
  if (isOffice) return <>{children}</>
  return (
    <Notice tone="info">
      Trang này dành cho quản lý và kế toán. Tài khoản kho dùng <Link className="font-medium underline" to="/returns/receiving">Nhận kiện</Link> và <Link className="font-medium underline" to="/returns/inspection">Trạm kiểm đếm</Link> (hồ sơ được phân công hoặc kiện do bạn nhận).
    </Notice>
  )
}

export function useReturnsConfig() {
  return useQuery({ queryKey: ['returns', 'config'], queryFn: () => get<ReturnsConfig>('/returns/config'), staleTime: 60_000 })
}
export function useReturnWarehouses() {
  return useQuery({ queryKey: ['returns', 'warehouses'], queryFn: () => get<Warehouse[]>('/wms/warehouses'), staleTime: 60_000, retry: false })
}
export function useReturnCarriers() {
  return useQuery({ queryKey: ['returns', 'carriers'], queryFn: () => get<CarrierOption[]>('/wms/carriers'), staleTime: 60_000, retry: false })
}
export function useReturnMembers(enabled = true) {
  return useQuery({ queryKey: ['returns', 'members'], queryFn: () => get<MemberOption[]>('/returns/members'), staleTime: 60_000, enabled })
}

export function ReadOnlyNotice() {
  return <Notice tone="info">Bạn chỉ có quyền xem. Các thao tác ghi dữ liệu đã được ẩn.</Notice>
}

export function StateBadge({ c }: { c: Pick<CaseBrief, 'primary_state' | 'state_label'> }) {
  return <Badge tone={STATE_TONE[c.primary_state] ?? 'gray'}>{c.state_label}</Badge>
}

export function InspectionBadge({ c }: { c: CaseBrief }) {
  if (!c.has_receipt && c.inspection_status === 'pending') return null
  if (c.inspection_stale) return <Badge tone="red">Nguồn đổi sau khi kiểm</Badge>
  if (c.inspection_partial) return <Badge tone="amber">Đã kiểm một phần</Badge>
  return <Badge tone={c.inspection_status === 'full' ? 'green' : c.inspection_status === 'pending' ? 'amber' : 'red'}>{c.inspection_label}</Badge>
}

export const itemsText = (c: CaseBrief) => c.items.map((i) => `${i.product_code}${i.variation ? ` (${i.variation})` : ''} × ${i.qty_expected}`).join(', ') || 'Chưa có dòng hàng'

/** Compact list of cases. ``onOpen`` gets the case id; ``selection`` adds checkboxes. */
export function CaseTable({ rows, onOpen, empty, selection }: {
  rows: CaseBrief[]; onOpen: (id: string) => void; empty?: string
  selection?: { picked: Set<string>; toggle: (c: CaseBrief) => void }
}) {
  if (!rows.length) return <div className="p-6 text-center text-sm text-ink-500">{empty ?? 'Không có hồ sơ.'}</div>
  return (
    <Table head={[...(selection ? [{ label: 'Chọn' }] : []), { label: 'Hồ sơ' }, { label: 'Mã vận đơn / đơn hàng' }, { label: 'Sàn / shop' }, { label: 'ĐVVC' }, { label: 'Trạng thái' }, { label: 'Hàng cần nhận' }, { label: 'Giá trị hàng', right: true }, { label: 'Ngày hoàn' }, { label: 'Phụ trách' }]}>
      {rows.map((c) => (
        <tr key={c.id} className="align-top hover:bg-ink-50">
          {selection && <Td><input type="checkbox" aria-label={`Chọn ${c.number}`} checked={selection.picked.has(c.id)} onChange={() => selection.toggle(c)} /></Td>}
          <Td><Copyable value={c.number} label="mã hồ sơ"><button type="button" className="whitespace-nowrap font-medium text-brand-700 hover:underline" onClick={() => onOpen(c.id)}>{c.number}</button></Copyable><div className="text-xs text-ink-500">{c.external_id}</div></Td>
          <Td><div className="num break-all">{c.tracking_codes.join(', ') || '—'}</div><div className="text-xs text-ink-500">{c.order_number}</div></Td>
          <Td>{channelLabel(c.order_channel)}<div className="text-xs text-ink-500">{c.shop}</div></Td>
          <Td>{c.carrier || '—'}</Td>
          <Td>
            <div className="flex flex-wrap gap-1">
              <StateBadge c={c} /><InspectionBadge c={c} />
              {c.processing_status !== 'pending' && <Badge tone="blue">{c.processing_label}</Badge>}
              {c.overdue && <Badge tone="red">Quá hạn</Badge>}
              {c.claims.open > 0 && <Badge tone="amber">{c.claims.open} khiếu nại mở</Badge>}
              {c.data_conflict && <Badge tone="amber">Cần xác minh</Badge>}
            </div>
          </Td>
          <Td className="max-w-[16rem] text-xs">{itemsText(c)}{c.has_receipt && c.quantity_known && <div className="text-ink-500">Thực nhận {fmtNum(c.received_qty)} / {fmtNum(c.expected_qty)}</div>}</Td>
          <Td right>{c.goods_value == null ? '—' : fmtVnd(c.goods_value)}</Td>
          <Td className="whitespace-nowrap">{fmtDate(c.return_date)}</Td>
          <Td>{c.assigned_name || '—'}</Td>
        </tr>
      ))}
    </Table>
  )
}
