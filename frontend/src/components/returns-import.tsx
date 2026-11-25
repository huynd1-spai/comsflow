import { Badge, Table, Td } from './ui'
import { channelLabel } from './returns-model'
import { fmtDate, fmtNum } from '../lib/format'

export interface PlanGroup {
  key: string; tracking_code: string; order_number: string; order_channel: string; carrier: string; return_date: string; reason_text: string
  items: { product_code: string; variation: string; qty: number }[]; outcome: 'new' | 'add_items' | 'exists'; case_number: string | null; order_status?: string | null
}
export interface PlanSummary { new_cases: number; add_items_cases: number; existing_cases: number; new_units: number; new_items: number }

export const OUTCOME: Record<PlanGroup['outcome'], { label: string; tone: 'green' | 'blue' | 'gray' }> = {
  new: { label: 'Tạo hồ sơ mới', tone: 'green' }, add_items: { label: 'Bổ sung dòng hàng', tone: 'blue' }, exists: { label: 'Đã có – bỏ qua', tone: 'gray' },
}

export function PlanTable({ groups, selected, onToggle }: { groups: PlanGroup[]; selected?: Set<string>; onToggle?: (key: string) => void }) {
  return (
    <Table head={[...(onToggle ? [{ label: '' }] : []), { label: 'Mã vận đơn / đơn hàng' }, { label: 'Kênh' }, { label: 'Ngày hoàn' }, { label: 'Lý do' }, { label: 'Hàng hoàn' }, { label: 'SL', right: true }, { label: 'Kết quả' }]}>
      {groups.map((g) => (
        <tr key={g.key} className={g.outcome === 'exists' ? 'text-ink-500' : ''}>
          {onToggle && <Td><input type="checkbox" aria-label={`Chọn ${g.order_number || g.tracking_code}`} disabled={g.outcome === 'exists'} checked={!!selected?.has(g.key)} onChange={() => onToggle(g.key)} /></Td>}
          <Td><div className="num">{g.tracking_code || '—'}</div><div className="text-xs text-ink-500">{g.order_number}{g.order_status === 'cancelled' ? ' · đơn hủy' : ''}</div></Td>
          <Td>{channelLabel(g.order_channel)}</Td>
          <Td>{fmtDate(g.return_date)}</Td>
          <Td>{g.reason_text || '—'}</Td>
          <Td>{g.items.map((i) => `${i.product_code}${i.variation ? ` (${i.variation})` : ''}`).join(', ') || 'Chưa có dòng hàng'}</Td>
          <Td right>{fmtNum(g.items.reduce((s, i) => s + i.qty, 0))}</Td>
          <Td><Badge tone={OUTCOME[g.outcome].tone}>{OUTCOME[g.outcome].label}</Badge>{g.case_number && <div className="text-xs text-ink-500">{g.case_number}</div>}</Td>
        </tr>
      ))}
    </Table>
  )
}

export function SummaryLine({ s }: { s: PlanSummary }) {
  return (
    <div className="flex flex-wrap gap-2 text-sm">
      <Badge tone="green">{s.new_cases} hồ sơ mới</Badge><Badge tone="blue">{s.add_items_cases} hồ sơ được bổ sung dòng</Badge><Badge tone="gray">{s.existing_cases} đã có, bỏ qua</Badge>
      <span className="text-ink-500">Tổng {fmtNum(s.new_units)} sản phẩm sẽ được thêm.</span>
    </div>
  )
}
