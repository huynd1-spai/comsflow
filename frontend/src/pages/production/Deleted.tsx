// "Lệnh đã xóa": soft-deleted orders keep their lines, receipts and log, and can be restored.
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { OrderList } from '../../components/production-order-list'
import { OrdersViews } from '../../components/production-orders-nav'
import type { Order } from '../../components/production-model'
import { ReadOnlyNotice } from '../../components/production-parts'
import { ErrorBox, PageHeader, Spinner } from '../../components/ui'
import { get } from '../../lib/api'

export default function ProductionDeleted() {
  const [params, setParams] = useSearchParams()
  const q = useQuery({ queryKey: ['production', 'orders', 'deleted'], queryFn: () => get<Order[]>('/production/orders', { deleted: true }) })
  return (
    <>
      <PageHeader title="Lệnh đã xóa" subtitle="Dữ liệu, biên nhận và nhật ký được giữ nguyên; có thể khôi phục. Mã lệnh đã dùng không được cấp lại." />
      <div className="space-y-6">
        <OrdersViews current="deleted" />
        <ReadOnlyNotice need="archive" />
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {q.data && <OrderList orders={q.data} mode="deleted" openId={params.get('order')} onOpen={(id) => setParams((p) => { const n = new URLSearchParams(p); if (id) n.set('order', id); else n.delete('order'); return n }, { replace: true })} />}
      </div>
    </>
  )
}
