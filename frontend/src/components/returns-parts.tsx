import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Badge, Notice, Table, Td } from './ui'
import { useAuth } from '../context/AuthContext'
import { get } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import {
  ageText, ageTone, channelLabel, CLAIM_NAME, DISP_NAME, STATUS_NAME, STATUS_TONE, type CaseStatus, type ClaimStatus, type Disposition, type ReturnCase, type ReturnsConfig,
} from './returns-model'

export function useReturnsWrite(): boolean {
  const { workspace } = useAuth()
  return !!workspace?.can.modules.returns.write
}

export function useReturnsConfig() {
  return useQuery({ queryKey: ['returns', 'config'], queryFn: () => get<ReturnsConfig>('/returns/config'), staleTime: 60_000 })
}

export function ReadOnlyNotice() {
  return <Notice tone="info">Bạn chỉ có quyền xem module Hàng hoàn. Các thao tác ghi dữ liệu đã được ẩn.</Notice>
}

export const StatusBadge = ({ status }: { status: CaseStatus }) => <Badge tone={STATUS_TONE[status]}>{STATUS_NAME[status]}</Badge>
export const AgeBadge = ({ days }: { days: number }) => <Badge tone={ageTone(days)}>{ageText(days)}</Badge>

export function DispositionBadge({ value }: { value: Disposition }) {
  const tone = value === 'pending' ? 'amber' : value === 'restock' ? 'green' : value === 'scrap' ? 'red' : 'blue'
  return <Badge tone={tone}>{DISP_NAME[value]}</Badge>
}

export function ClaimBadge({ status }: { status: ClaimStatus }) {
  if (status === 'none') return null
  const tone = status === 'paid' ? 'green' : status === 'rejected' ? 'red' : 'amber'
  return <Badge tone={tone}>{CLAIM_NAME[status]}</Badge>
}

/** Compact list of cases with links to the inspection or aftercare editor. */
export function CaseTable({ rows, to, empty, showAge = true }: { rows: ReturnCase[]; to: 'inspection' | 'aftercare'; empty?: string; showAge?: boolean }) {
  if (!rows.length) return <div className="p-6 text-center text-sm text-ink-500">{empty ?? 'Không có hồ sơ.'}</div>
  return (
    <Table head={[{ label: 'Hồ sơ' }, { label: 'Mã vận đơn / đơn hàng' }, { label: 'Kênh' }, { label: 'Trạng thái' }, { label: 'SL dự kiến', right: true }, ...(showAge ? [{ label: 'Tuổi' }] : []), { label: 'Ngày hoàn' }]}>
      {rows.map((c) => (
        <tr key={c.id} className="hover:bg-ink-50">
          <Td><Link className="font-medium text-brand-700 hover:underline" to={`/returns/${to}?case=${c.id}`}>{c.number}</Link></Td>
          <Td><div className="num">{c.tracking_code || '—'}</div><div className="text-xs text-ink-500">{c.order_number}</div></Td>
          <Td>{channelLabel(c.order_channel)}</Td>
          <Td><div className="flex flex-wrap items-center gap-1"><StatusBadge status={c.status} />{c.unmatched && <Badge tone="red">Không khớp</Badge>}<ClaimBadge status={c.claim_status} /></div></Td>
          <Td right>{fmtNum(c.totals.expected)}</Td>
          {showAge && <Td>{['expected', 'received', 'inspecting'].includes(c.status) ? <AgeBadge days={c.age_days} /> : '—'}</Td>}
          <Td>{fmtDate(c.return_date)}</Td>
        </tr>
      ))}
    </Table>
  )
}
