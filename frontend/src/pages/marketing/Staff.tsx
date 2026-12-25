import { useQuery } from '@tanstack/react-query'
import { Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'

interface Row { owner: string; bookings: number; shop: number; agency: number; booking_fee: number; agency_fee: number; cost: number; paid: number }

export default function Staff() {
  const q = useQuery({ queryKey: ['marketing', 'staff'], queryFn: () => get<{ items: Row[]; note: string }>('/marketing/staff') })
  return (
    <>
      <PageHeader title="Hiệu suất nhân viên booking" subtitle="Số booking và chi phí hợp tác theo người phụ trách." />
      <div className="space-y-6">
        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        <Card padded={false}>
          {q.data?.items.length === 0 ? <div className="p-4"><Empty>Chưa có booking. Chọn "Nhân viên booking" khi tạo booking.</Empty></div> : (
            <Table paginate unit="nhân viên" pageParam="p18" head={[{ label: 'Nhân viên' }, { label: 'Booking', right: true }, { label: 'Shop', right: true }, { label: 'Agency', right: true }, { label: 'Booking fee', right: true }, { label: 'Phí Agency', right: true }, { label: 'Chi phí quản lý', right: true }, { label: 'Đã trả', right: true }]}>
              {(q.data?.items ?? []).map((r) => <tr key={r.owner}><Td className="font-medium">{r.owner}</Td><Td right>{r.bookings}</Td><Td right>{r.shop}</Td><Td right>{r.agency}</Td><Td right>{fmtNum(r.booking_fee)}</Td><Td right>{fmtNum(r.agency_fee)}</Td><Td right className="font-semibold">{fmtNum(r.cost)}</Td><Td right>{fmtNum(r.paid)}</Td></tr>)}
            </Table>
          )}
        </Card>
        {q.data && <Notice tone="info">{q.data.note}</Notice>}
      </div>
    </>
  )
}
