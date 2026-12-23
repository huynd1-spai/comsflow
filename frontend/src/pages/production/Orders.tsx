// "Lên đơn sản xuất" (/production/orders/new) and "Quản lý đơn sản xuất" (/production/orders): the order editor, the list,
// the share report (list + chart) and the progress board. History and deleted orders share the same view bar.
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { OrderFormModal } from '../../components/production-order-form'
import { dropOrderDraft, readOrderDraft } from '../../components/production-order-draft'
import { OrderList } from '../../components/production-order-list'
import { OrdersViews } from '../../components/production-orders-nav'
import { PendingPanel, ShareReport } from '../../components/production-order-reports'
import { ProgressBoard } from '../../components/production-progress'
import type { Order, QuickLine } from '../../components/production-model'
import { ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { Button, ErrorBox, Notice, PageHeader, Spinner, toastResult } from '../../components/ui'
import { get } from '../../lib/api'
import { useKept } from '../../lib/kept'

type View = 'list' | 'share' | 'progress'
const VIEWS: View[] = ['list', 'share', 'progress']

export default function ProductionOrders({ startNew = false }: { startNew?: boolean }) {
  const perms = usePermissions()
  const location = useLocation()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const link = params.get('tab')
  const [tab, setTab] = useKept<View>('ProductionOrders.tab', 'list', VIEWS.includes(link as View) ? (link as View) : null)
  // lines handed over by "Lên lệnh nhanh", or an order that was being typed before a trip to the product page
  const [quick, setQuick] = useState<QuickLine[] | null>(() => (location.state as { quick?: QuickLine[] } | null)?.quick ?? null)
  const [resume] = useState(() => (startNew && params.get('resume') === '1' ? readOrderDraft() : null))
  const setFlash = toastResult
  const openId = params.get('order')
  const setOpen = (id: string | null) => setParams((p) => { const n = new URLSearchParams(p); if (id) n.set('order', id); else n.delete('order'); return n }, { replace: true })
  const closeForm = () => {
    setQuick(null); dropOrderDraft()
    navigate(startNew ? '/production/orders' : location.pathname + location.search, { replace: true, state: null })
  }

  const q = useQuery({ queryKey: ['production', 'orders'], queryFn: () => get<Order[]>('/production/orders') })

  return (
    <>
      <PageHeader title={startNew ? 'Tạo lệnh sản xuất' : 'Lệnh sản xuất'}
        subtitle={startNew ? 'Lệnh mới luôn là Nháp; chỉ "Xác nhận sản xuất" (mỗi dòng có mẫu chốt) mới đưa vào sản xuất.' : 'Danh sách lệnh, tỷ trọng mã chờ sản xuất, tiến độ, lịch sử giao nhận và lệnh đã xóa.'}
        actions={perms.order && !startNew ? <Button onClick={() => navigate('/production/orders/new')}><Plus className="h-4 w-4" />Tạo lệnh sản xuất</Button> : undefined} />
      {startNew && (perms.order
        ? <OrderFormModal page order={null} quick={quick ?? []} resume={resume} onClose={closeForm} onSaved={(o) => { closeForm(); setFlash(`Đã lưu lệnh ${o.code}.`) }} />
        : <ReadOnlyNotice need="order" />)}
      {!startNew && <div className="space-y-6">
        <ReadOnlyNotice need="order" />
        <OrdersViews current={tab} onSelect={setTab} />
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {q.data && tab === 'list' && (
          <>
            <OrderList orders={q.data} mode="orders" openId={openId} onOpen={setOpen} />
            <PendingPanel onOpen={setOpen} />
          </>
        )}
        {tab === 'share' && <ShareReport onOpen={(id) => { setTab('list'); setOpen(id) }} />}
        {q.data && tab === 'progress' && <ProgressBoard orders={q.data} onOpen={(id) => { setTab('list'); setOpen(id) }} />}
        {openId && tab !== 'list' && !q.isLoading && <Notice tone="info">Đang mở lệnh từ báo cáo. <Button size="sm" variant="secondary" onClick={() => setTab('list')}>Xem trong danh sách lệnh</Button></Notice>}
        <Notice tone="info">"Đã gửi xưởng" chỉ là thông tin nội bộ: ứng dụng không gửi email hay tin nhắn. Nhận hàng không tự cộng tồn kho; tồn chỉ tăng khi duyệt QC (nếu đã bật ở Sổ kho ERP). Xóa mềm khác với hủy phần còn chờ.</Notice>
      </div>}
      {!startNew && quick && perms.order && <OrderFormModal order={null} quick={quick} resume={resume} onClose={closeForm} onSaved={(o) => { closeForm(); setFlash(`Đã lưu lệnh ${o.code}.`) }} />}
    </>
  )
}
