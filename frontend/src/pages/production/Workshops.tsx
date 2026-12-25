// "Xưởng": workshops are Master Data partners of type supplier.
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useCapabilities, useRefresh } from '../../components/production-quality-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, PageHeader, Spinner, Table, Td, Copyable } from '../../components/ui'
import { get, post } from '../../lib/api'
import { fmtNum } from '../../lib/format'

interface Workshop { id: string; code: string; name: string; status: string; orders: number; pending: number }

export default function ProductionWorkshops() {
  const can = useCapabilities()
  const refresh = useRefresh()
  const [name, setName] = useState('')
  const q = useQuery({ queryKey: ['production', 'workshops'], queryFn: () => get<Workshop[]>('/production/workshops') })
  const add = useMutation({ meta: { success: 'Đã thêm xưởng.' }, mutationFn: () => post('/production/workshops', { name }), onSuccess: () => { setName(''); refresh() } })
  return (
    <>
      <PageHeader title="Xưởng sản xuất" subtitle="Dùng chung với Đối tác (loại nhà cung cấp) ở Master Data." />
      <div className="space-y-6">
        {can('settings') && <Card><div className="flex flex-wrap items-end gap-2"><Field label="Tên xưởng mới" className="min-w-[14rem] flex-1"><input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field><Button disabled={!name.trim()} loading={add.isPending} onClick={() => add.mutate()}>Thêm xưởng</Button></div><ErrorBox error={add.error} /></Card>}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {q.data && <Card padded={false}>{!q.data.length ? <div className="p-4"><Empty>Chưa có xưởng.</Empty></div> : (
          <Table paginate unit="xưởng" head={[{ label: 'Mã' }, { label: 'Xưởng' }, { label: 'Lệnh', right: true }, { label: 'Chờ giao', right: true }, { label: 'Trạng thái' }, { label: '' }]}>
            {q.data.map((w) => <tr key={w.id}><Td><Copyable value={w.code} label="mã xưởng">{w.code}</Copyable></Td><Td className="min-w-40">{w.name}</Td><Td right>{fmtNum(w.orders)}</Td><Td right>{fmtNum(w.pending)}</Td><Td><Badge tone={w.status === 'active' ? 'green' : 'gray'}>{w.status === 'active' ? 'Đang dùng' : 'Ngừng'}</Badge></Td><Td><Link className="whitespace-nowrap underline" to={`/production/defects?supplier=${encodeURIComponent(w.name)}`}>Hàng lỗi</Link></Td></tr>)}
          </Table>
        )}</Card>}
      </div>
    </>
  )
}
