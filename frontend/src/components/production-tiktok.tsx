// Look at the orders and products of the linked TikTok Shop (through TikToday) before anything is allowed to reach the figures.
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { get } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { TikTokProducts } from './production-tiktok-products'
import { NoTikTokShop } from './tiktok-shops'
import { Badge, Button, Empty, ErrorBox, Field, Modal, Notice, Table, Td } from './ui'

interface Row {
  order_id: string; date: string; status: string; product_name: string; variation: string; seller_sku: string
  code: string; color: string; size: string; qty: number; kind: 'single' | 'combo' | 'unknown' | 'excluded'; reason: string; in_catalogue: boolean
}
interface Shop { id: string; name: string; region: string; error: string; orders?: number; complete?: boolean; rows?: Row[] }
interface Result { since: string; until: string; shops: Shop[]; quota_left: string | null }

const STATUS: Record<string, string> = {
  UNPAID: 'Chưa thanh toán', ON_HOLD: 'Tạm giữ', AWAITING_SHIPMENT: 'Chờ gửi', PARTIALLY_SHIPPING: 'Gửi một phần',
  AWAITING_COLLECTION: 'Chờ lấy hàng', IN_TRANSIT: 'Đang giao', DELIVERED: 'Đã giao', COMPLETED: 'Hoàn tất', CANCELLED: 'Đã hủy',
}

function Recognised({ r }: { r: Row }) {
  if (r.kind === 'single') return (
    <><b>{r.code}</b> · {r.color} · {r.size} <Badge tone={r.in_catalogue ? 'green' : 'amber'}>{r.in_catalogue ? 'Có trong danh mục' : 'Chưa có trong danh mục'}</Badge></>
  )
  const why = r.code === 'CHƯA RÕ MÃ' ? 'Thiếu mã sản phẩm' : r.reason || 'Chưa đọc được'
  return <><Badge tone="amber">{why}</Badge>{r.kind === 'unknown' && (r.color || r.size) && <div className="mt-1 text-xs text-ink-500">Đọc được: {r.color} · {r.size}</div>}</>
}

export function TikTokModal({ onClose }: { onClose: () => void }) {
  const [tab, setTab] = useState<'orders' | 'products'>('orders')
  const [days, setDays] = useState('30')
  const [stale, setStale] = useState(false) // a product code was chosen after the orders were read
  // Read only on request: every call costs TikToday quota.
  const load = useMutation({ mutationFn: (n: string) => get<Result>('/production/sales/tiktok', { days: n }), onSuccess: () => setStale(false) })
  const data = load.data
  const noCode = data?.shops.some((s) => s.rows?.some((r) => r.kind === 'unknown'))
  return (
    <Modal open wide title="TikTok Shop (xem thử)" onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      <div className="space-y-3 text-sm">
        <Notice tone="info">Chỉ để xem và đối chiếu mã. <b>Không ghi vào số bán hay danh mục</b> và không lưu thông tin người mua. Nguồn: TikToday (bên thứ ba), mỗi lần lấy tốn hạn mức của tài khoản.</Notice>
        <div role="tablist" className="flex gap-1">
          {([['orders', 'Đơn hàng'], ['products', 'Sản phẩm']] as const).map(([k, label]) =>
            <Button key={k} role="tab" aria-selected={tab === k} size="sm" variant={tab === k ? 'primary' : 'secondary'} onClick={() => setTab(k)}>{label}</Button>)}
        </div>
        {/* both stay mounted so that switching tabs does not spend quota again */}
        <div className={tab === 'products' ? '' : 'hidden'}><TikTokProducts onCodeChange={() => setStale(true)} /></div>
        <div className={tab === 'orders' ? 'space-y-3' : 'hidden'}>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Đơn tạo trong"><select value={days} onChange={(e) => { setDays(e.target.value); load.reset() }}><option value="1">Hôm nay</option><option value="7">7 ngày</option><option value="30">30 ngày</option></select></Field>
          <Button loading={load.isPending} onClick={() => load.mutate(days)}>Lấy đơn</Button>
        </div>
        <ErrorBox error={load.error} />
        {stale && data && <Notice tone="info">Bạn vừa đổi mã ghép. Bấm “Lấy đơn” để đọc lại.</Notice>}
        {data && data.shops.length === 0 && <NoTikTokShop />}
        {data?.shops.map((s) => (
          s.error ? <Notice key={s.id} tone="warning"><b>{s.name}</b>: không lấy được đơn. {s.error}</Notice> : (
          <section key={s.id} className="space-y-2">
            <h3 className="font-semibold">{s.name} ({s.region}) · {fmtNum(s.orders ?? 0)} đơn từ {fmtDate(data.since)} đến {fmtDate(data.until)}</h3>
            {!s.complete && <Notice tone="warning">Shop có nhiều đơn hơn mức lấy một lần: danh sách này chưa đủ.</Notice>}
            {!s.rows?.length ? <Empty>Không có đơn trong khoảng này.</Empty> : (
              <Table paginate unit="dòng" pageParam="ptt" head={[{ label: 'Đơn' }, { label: 'Sản phẩm trên TikTok' }, { label: 'SL', right: true }, { label: 'Hệ thống đọc được' }]}>
                {s.rows.map((r, i) => (
                  <tr key={`${r.order_id}-${i}`}>
                    <Td>{fmtDate(r.date)}<div className="text-xs">{STATUS[r.status] ?? r.status}</div><div className="max-w-24 truncate text-xs text-ink-500" title={r.order_id}>{r.order_id}</div></Td>
                    <Td className="max-w-60 whitespace-normal">{r.product_name}<div className="text-xs text-ink-500">{r.variation} · Seller SKU: {r.seller_sku || 'để trống'}</div></Td>
                    <Td right>{fmtNum(r.qty)}</Td>
                    <Td><Recognised r={r} /></Td>
                  </tr>
                ))}
              </Table>
            )}
          </section>
          )
        ))}
        {noCode && <Notice tone="warning">Dòng thiếu mã: sang tab <b>Sản phẩm</b> chọn mã nội bộ cho sản phẩm đó, một lần là đọc được cả đơn cũ.</Notice>}
        {data?.quota_left != null && <p className="text-xs text-ink-500">Hạn mức TikToday còn lại: {data.quota_left} lượt.</p>}
        </div>
      </div>
    </Modal>
  )
}
