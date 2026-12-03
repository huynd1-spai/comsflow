import { useNavigate } from 'react-router-dom'
import { Tabs } from './ui'

export type OrdersView = 'list' | 'share' | 'progress' | 'history' | 'deleted'
const TABS: [OrdersView, string][] = [['list', 'Danh sách lệnh'], ['share', 'Tỷ trọng mã chờ sản xuất'], ['progress', 'Tiến độ sản xuất'], ['history', 'Lịch sử & giao nhận'], ['deleted', 'Lệnh đã xóa']]

/**
 * The views of "Quản lý đơn sản xuất". The first three live on /production/orders, the other two keep their own
 * address, so every view can be bookmarked and the sidebar keeps showing this one function as current.
 */
export function OrdersViews({ current, onSelect }: { current: OrdersView; onSelect?: (v: 'list' | 'share' | 'progress') => void }) {
  const navigate = useNavigate()
  const go = (v: OrdersView) => {
    if (v === 'history') navigate('/production/history')
    else if (v === 'deleted') navigate('/production/deleted')
    else if (onSelect) onSelect(v)
    else navigate(`/production/orders?tab=${v}`)
  }
  return <Tabs label="Các chế độ xem của quản lý đơn sản xuất" value={current} onChange={go} tabs={TABS} />
}
