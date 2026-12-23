// "Lịch sử & giao nhận": every live order with its delivery progress, recent deliveries and the activity log.
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { OrderList } from '../../components/production-order-list'
import { OrdersViews } from '../../components/production-orders-nav'
import { ReceivingReport } from '../../components/production-receiving-report'
import { REVISION_LABEL, fmtDateTime, type Activity, type Order, type Receipt } from '../../components/production-model'
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Spinner, Table, Td, Copyable } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

interface Costs { finance_visible: boolean; note: string; items: { product_code: string; qty: number; avg_cost: number; finance_cost: number | null; diff: number | null }[] }

export default function ProductionHistory() {
  const { from, to } = usePeriod()
  const [params, setParams] = useSearchParams()
  const [showCosts, setShowCosts] = useState(false)
  const [showReport, setShowReport] = useState(false)
  const openId = params.get('order')
  const setOpen = (id: string | null) => setParams((p) => { const n = new URLSearchParams(p); if (id) n.set('order', id); else n.delete('order'); return n }, { replace: true })
  const orders = useQuery({ queryKey: ['production', 'orders'], queryFn: () => get<Order[]>('/production/orders') })
  const receipts = useQuery({ queryKey: ['production', 'receipts', from, to], queryFn: () => get<Receipt[]>('/production/receipts', { date_from: from, date_to: to }) })
  const activity = useQuery({ queryKey: ['production', 'activity', from, to], queryFn: () => get<Activity[]>('/production/activity', { date_from: from, date_to: to }) })
  const costs = useQuery({ queryKey: ['production', 'costs'], queryFn: () => get<Costs>('/production/cost-suggestions'), enabled: showCosts })

  return (
    <>
      <PageHeader title="Lịch sử & giao nhận" subtitle={`Tiến độ mọi lệnh; đợt giao và nhật ký trong kỳ ${fmtDate(from)} – ${fmtDate(to)} (đổi kỳ ở thanh trên cùng).`} />
      <div className="space-y-6">
        <OrdersViews current="history" />
        <ErrorBox error={orders.error} onRetry={() => orders.refetch()} />
        {orders.isLoading && <Spinner />}
        {orders.data && <OrderList orders={orders.data} mode="history" openId={openId} onOpen={setOpen} />}

        <Button size="sm" variant="secondary" aria-expanded={showReport} onClick={() => setShowReport(!showReport)}>{showReport ? 'Ẩn báo cáo hàng về' : 'Báo cáo hàng về (đã / chưa đối chiếu)'}</Button>
        {showReport && <ReceivingReport />}

        <Card title="Đợt giao trong kỳ" padded={false}>
          <ErrorBox error={receipts.error} />
          {receipts.data && (receipts.data.length === 0 ? <div className="p-4"><Empty>Chưa có đợt giao nào trong kỳ.</Empty></div> : (
            <Table paginate unit="phiếu" head={[{ label: 'Phiếu' }, { label: 'Ngày nhận' }, { label: 'Lệnh' }, { label: 'Xưởng (lúc nhận)' }, { label: 'Số lượng', right: true }, { label: 'Người ghi nhận' }, { label: 'Ghi chú' }]}>
              {receipts.data.map((r) => (
                <tr key={r.id}><Td><Copyable value={r.number} label="số phiếu"><b>{r.number}</b></Copyable> {r.void && <Badge tone="red">Đã đảo</Badge>}</Td><Td>{fmtDate(r.date)}</Td>
                  <Td><Copyable value={r.order_code} label="mã lệnh"><button type="button" className="font-semibold text-brand-700 hover:underline" onClick={() => setOpen(r.order_id)}>{r.order_code}</button></Copyable></Td>
                  <Td>{r.supplier}</Td><Td right className={r.void ? 'line-through' : ''}>{fmtNum(r.total)}</Td><Td>{r.actor}</Td><Td className="max-w-xs text-xs text-ink-500">{r.note}</Td></tr>
              ))}
            </Table>
          ))}
        </Card>

        <Card title="Nhật ký thao tác trong kỳ" padded={false}>
          <ErrorBox error={activity.error} />
          {activity.data && (activity.data.length === 0 ? <div className="p-4"><Empty>Không có thao tác nào trong kỳ.</Empty></div> : (
            <ul className="max-h-96 divide-y divide-ink-100 overflow-y-auto text-sm">
              {activity.data.map((a) => <li key={a.id} className="px-4 py-2"><b>{REVISION_LABEL[a.action] ?? a.action}</b> <button type="button" className="font-semibold text-brand-700 hover:underline" onClick={() => setOpen(a.order_id)}>{a.code}</button> <span className="text-ink-500">· {a.actor} · {fmtDateTime(a.at)}{a.reason && ` · ${a.reason}`}</span></li>)}
            </ul>
          ))}
        </Card>

        <Card title="Giá nhập (tùy chọn)" actions={<Button size="sm" variant="secondary" aria-expanded={showCosts} onClick={() => setShowCosts(!showCosts)}>{showCosts ? 'Ẩn' : 'Xem'}</Button>}>
          {!showCosts && <p className="text-sm text-ink-500">Chỉ dùng khi lệnh có nhập đơn giá. Không ảnh hưởng quy trình đặt và nhận hàng.</p>}
          {showCosts && costs.data && (
            <div className="space-y-2">
              <p className="text-sm text-ink-500">{costs.data.note}</p>
              {costs.data.items.length === 0 ? <Empty>Chưa có đợt giao nào có đơn giá.</Empty> : (
                <Table head={[{ label: 'Mã' }, { label: 'SL có giá', right: true }, { label: 'Giá nhập bình quân', right: true }, { label: 'Giá vốn Tài chính', right: true }, { label: 'Chênh lệch', right: true }]}>
                  {costs.data.items.map((c) => <tr key={c.product_code}><Td>{c.product_code}</Td><Td right>{fmtNum(c.qty)}</Td><Td right>{fmtVnd(c.avg_cost)}</Td><Td right>{c.finance_cost != null ? fmtVnd(c.finance_cost) : costs.data!.finance_visible ? 'Chưa có' : 'Ẩn theo quyền'}</Td><Td right>{c.diff == null ? '—' : fmtVnd(c.diff)}</Td></tr>)}
                </Table>
              )}
            </div>
          )}
        </Card>
      </div>
    </>
  )
}
