// "Gối lệnh sản xuất": order list, order editor, pending table and the share report.
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { OrderFormModal } from '../../components/production-order-form'
import { OrderList } from '../../components/production-order-list'
import { PendingPanel, ShareReport } from '../../components/production-order-reports'
import type { Order, QuickLine } from '../../components/production-model'
import { ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { Button, ErrorBox, Notice, PageHeader, Spinner, toastResult } from '../../components/ui'
import { get } from '../../lib/api'
import { useKept } from '../../lib/kept'

export default function ProductionOrders() {
  const perms = usePermissions()
  const location = useLocation()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [tab, setTab] = useKept<'list' | 'share'>('ProductionOrders.tab', 'list')
  // lines handed over by "Lên lệnh nhanh" on the forecast page
  const [quick, setQuick] = useState<QuickLine[] | null>(() => (location.state as { quick?: QuickLine[] } | null)?.quick ?? null)
  const setFlash = toastResult
  const openId = params.get('order')
  const setOpen = (id: string | null) => setParams(id ? { order: id } : {}, { replace: true })
  const closeForm = () => { setQuick(null); navigate(location.pathname + location.search, { replace: true, state: null }) }

  const q = useQuery({ queryKey: ['production', 'orders'], queryFn: () => get<Order[]>('/production/orders') })

  return (
    <>
      <PageHeader title="Đơn sản xuất" subtitle="Lệnh nháp → duyệt xác nhận theo mẫu chốt → nhận nhiều đợt → QC → chốt có duyệt."
        actions={perms.order ? <Button onClick={() => setQuick([])}><Plus className="h-4 w-4" />Tạo lệnh sản xuất</Button> : undefined} />
      <div className="space-y-6">
        <ReadOnlyNotice need="order" />
        <div role="tablist" className="flex gap-1">
          <Button role="tab" aria-selected={tab === 'list'} size="sm" variant={tab === 'list' ? 'primary' : 'secondary'} onClick={() => setTab('list')}>Danh sách lệnh</Button>
          <Button role="tab" aria-selected={tab === 'share'} size="sm" variant={tab === 'share' ? 'primary' : 'secondary'} onClick={() => setTab('share')}>Báo cáo tỷ trọng sản phẩm</Button>
        </div>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {q.data && tab === 'list' && (
          <>
            <OrderList orders={q.data} mode="orders" openId={openId} onOpen={setOpen} />
            <PendingPanel onOpen={setOpen} />
          </>
        )}
        {tab === 'share' && <ShareReport onOpen={(id) => { setTab('list'); setOpen(id) }} />}
        <Notice tone="info">Lệnh mới luôn là Nháp; chỉ "Xác nhận sản xuất" (mỗi dòng có mẫu chốt) mới đưa vào sản xuất. "Đã gửi xưởng" chỉ là thông tin nội bộ: ứng dụng không gửi email hay tin nhắn. Nhận hàng không tự cộng tồn kho. Xóa mềm khác với hủy phần còn chờ.</Notice>
      </div>
      {quick && perms.order && <OrderFormModal order={null} quick={quick} onClose={closeForm} onSaved={(o) => { closeForm(); setFlash(`Đã lưu lệnh ${o.code}.`) }} />}
    </>
  )
}
