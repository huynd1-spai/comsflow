import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { get } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { Badge, Button, CopyButton, Drawer, ErrorBox, Notice, Spinner, Table, Td } from './ui'
import type { OrderDetail, SalesOrder, UnifiedOrder } from './orders-model'
import { OrderChannelBadge, OrderStatusBadge, channelName } from './orders-parts'
import type { RetailAmounts, RetailLineDto } from './retail-model'

const LONG = 140

function show(v: unknown): string {
  if (v == null) return ''
  if (typeof v === 'string') return v
  if (typeof v === 'number' || typeof v === 'boolean') return String(v)
  try { return JSON.stringify(v) } catch { return String(v) }
}

/** One raw imported row as key/value pairs; empty cells are hidden, long values collapse. */
function RawRow({ row, index, total }: { row: Record<string, unknown>; index: number; total: number }) {
  const entries = Object.entries(row).map(([k, v]) => [k, show(v)] as const)
  const filled = entries.filter(([, v]) => v.trim() !== '')
  const hidden = entries.length - filled.length
  return (
    <section aria-label={`Dòng dữ liệu ${index + 1}`} className="rounded-lg border border-ink-100">
      {total > 1 && <h4 className="border-b border-ink-100 bg-ink-50 px-3 py-1.5 text-xs font-semibold text-ink-700">Dòng {index + 1}/{total}</h4>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <tbody className="divide-y divide-ink-100">
            {filled.map(([k, v]) => (
              <tr key={k} className="align-top">
                <th scope="row" className="w-2/5 min-w-[8rem] px-3 py-1.5 text-left text-xs font-medium text-ink-500">{k}</th>
                <td className="break-words px-3 py-1.5">
                  {v.length > LONG
                    ? <details><summary className="cursor-pointer text-ink-700">{v.slice(0, 80)}… <span className="text-xs text-brand-600 underline">xem đầy đủ</span></summary><p className="mt-1 whitespace-pre-wrap break-all">{v}</p></details>
                    : v}
                </td>
              </tr>
            ))}
            {filled.length === 0 && <tr><td className="px-3 py-2 text-ink-500">Dòng không có dữ liệu.</td></tr>}
          </tbody>
        </table>
      </div>
      {hidden > 0 && <p className="border-t border-ink-100 px-3 py-1 text-xs text-ink-500">Đã ẩn {hidden} trường trống.</p>}
    </section>
  )
}

/** Lines + amounts of a native order (retail / wholesale / internal). */
export function OrderLinesView({ lines, amounts, hideCost }: { lines: RetailLineDto[]; amounts: RetailAmounts; hideCost?: boolean }) {
  return (
    <div className="space-y-3">
      <Table head={[{ label: 'Mã' }, { label: 'Sản phẩm / phân loại' }, { label: 'SL', right: true }, { label: 'Đơn giá', right: true }, { label: 'Giảm', right: true }, { label: 'Thành tiền', right: true }, ...(hideCost ? [] : [{ label: 'Giá vốn', right: true }])]}>
        {lines.map((l, i) => {
          const a = amounts.lines[i]
          return (
            <tr key={l.id ?? i}>
              <Td className="whitespace-nowrap font-medium">{l.product_code}</Td>
              <Td><div>{l.product_name || '—'}</div>{l.variation && <div className="text-xs text-ink-500">{l.variation}</div>}</Td>
              <Td right>{fmtNum(l.quantity)}</Td>
              <Td right>{fmtNum(l.unit_price)}</Td>
              <Td right>{a ? fmtNum(a.discount) : '—'}</Td>
              <Td right>{a ? fmtNum(a.net) : '—'}</Td>
              {!hideCost && <Td right>{a?.cogs == null ? <Badge tone="amber">Thiếu</Badge> : fmtNum(a.cogs)}</Td>}
            </tr>
          )
        })}
      </Table>
      <dl className="num ml-auto max-w-sm space-y-1 text-sm">
        <AmountRow label="Tiền hàng gốc" value={fmtVnd(amounts.gross)} />
        <AmountRow label="Giảm theo dòng" value={`− ${fmtVnd(amounts.line_discount)}`} />
        <AmountRow label="Giảm toàn đơn" value={`− ${fmtVnd(amounts.order_discount)}`} />
        <AmountRow label="Phí vận chuyển thu khách" value={`+ ${fmtVnd(amounts.shipping_charged)}`} />
        <AmountRow label="Doanh thu đơn" value={fmtVnd(amounts.revenue)} strong />
        {!hideCost && <>
          <AmountRow label={amounts.missing_cost ? 'Giá vốn (còn dòng thiếu)' : 'Giá vốn'} value={`− ${fmtVnd(amounts.cogs)}`} />
          <AmountRow label="Chi trực tiếp khác" value={`− ${fmtVnd(amounts.direct_other)}`} />
        </>}
        <AmountRow label="Còn phải trả" value={fmtVnd(amounts.remaining)} />
      </dl>
    </div>
  )
}

function AmountRow({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={`flex justify-between gap-3 ${strong ? 'border-t border-ink-100 pt-1 font-semibold' : ''}`}>
      <dt className="text-ink-700">{label}</dt><dd className="text-right">{value}</dd>
    </div>
  )
}

export function OrderDetailModal({ order, onClose }: { order: UnifiedOrder; onClose: () => void }) {
  const { workspace } = useAuth()
  const q = useQuery({
    queryKey: ['orders', 'detail', order.channel, order.ref],
    queryFn: () => get<OrderDetail>(`/orders/detail/${order.channel}/${encodeURIComponent(order.ref)}`),
  })
  const d = q.data
  // GET /orders/detail does not enrich partner_name (backend/app/routers/orders.py:72); the /orders/sales/{id} endpoint does.
  const native = d && (d.channel === 'wholesale' || d.channel === 'internal') && 'order' in d ? d.order : null
  const needPartner = !!native && !!native.partner_id && !native.partner_name
  const partner = useQuery({
    queryKey: ['orders', 'sales-one', native?.id],
    queryFn: () => get<SalesOrder>(`/orders/sales/${native?.id}`),
    enabled: needPartner,
  })

  return (
    <Drawer open wide title={`Đơn ${order.number}`} subtitle={<span className="inline-flex items-center gap-1">Số đơn {order.number}<CopyButton value={order.number} label="số đơn" /></span>}
      onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <OrderChannelBadge channel={order.channel} />
          <OrderStatusBadge status={order.status} label={order.status_label} />
          {order.status_text && order.status_text !== order.status_label && <span className="text-ink-500">({order.status_text})</span>}
          <span className="text-ink-500">· {fmtDate(order.date)}</span>
          {order.customer && <span className="text-ink-700">· {order.customer}</span>}
        </div>

        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />

        {d && (d.channel === 'tiktok' || d.channel === 'shopee') && 'rows' in d && (
          <>
            <Notice tone="info">
              Dữ liệu này đến từ <strong>file đã nhập</strong> ({channelName(d.channel)}), không phải đơn tạo trong ERP nên chỉ xem, không sửa được. Muốn cập nhật, hãy nhập lại file mới ở Tài chính &gt; Trung tâm dữ liệu
              {workspace?.can.finance && <> (<Link to="/finance/imports" className="font-medium underline">mở Trung tâm dữ liệu</Link>)</>}.
            </Notice>
            <p className="text-sm text-ink-700">
              Mã đơn <span className="font-medium">{d.ref}</span> gồm <span className="num font-medium">{d.rows.length}</span> dòng trong file.
              {' '}Tổng số lượng <span className="num font-medium">{fmtNum(order.qty)}</span>, doanh thu tính được <span className="num font-medium">{fmtVnd(order.revenue)}</span>.
            </p>
            <div className="space-y-3">{d.rows.map((r, i) => <RawRow key={i} row={r} index={i} total={d.rows.length} />)}</div>
          </>
        )}

        {d && d.channel === 'retail' && 'order' in d && (
          <>
            <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
              <Info label="Khách hàng" value={d.order.customer_name} />
              {!d.order.finance_hidden && <>
                <Info label="Điện thoại" value={d.order.phone} />
                <Info label="Địa chỉ" value={d.order.address} />
              </>}
              <Info label="Nguồn / thanh toán" value={[d.order.source, d.order.payment_method].filter(Boolean).join(' · ')} />
              <Info label="Ghi chú" value={d.order.note} />
            </dl>
            <OrderLinesView lines={d.order.lines} amounts={d.order.amounts} hideCost={d.order.finance_hidden} />
            {d.order.finance_hidden && <p className="text-sm text-ink-500">Giá vốn, chi phí và liên hệ của khách chỉ hiện với tài khoản có quyền Tài chính.</p>}
            {workspace?.can.finance
              ? <p className="text-sm">Sửa hoặc hủy đơn bán lẻ ở <Link to="/finance/retail" className="font-medium text-brand-600 underline">Tài chính &gt; Bán lẻ</Link>.</p>
              : <p className="text-sm text-ink-500">Đơn bán lẻ chỉ được sửa bởi tài khoản có quyền Tài chính.</p>}
          </>
        )}

        {d && (d.channel === 'wholesale' || d.channel === 'internal') && 'order' in d && (
          <>
            <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
              <Info label="Đối tác" value={d.order.partner_name ?? partner.data?.partner_name ?? (needPartner && partner.isLoading ? 'Đang tải…' : '')} />
              <Info label="Tên khách / người nhận" value={d.order.customer_name} />
              <Info label="Điện thoại" value={d.order.phone} />
              <Info label="Địa chỉ" value={d.order.address} />
              {d.channel === 'internal' && <Info label="Mục đích" value={d.order.purpose} />}
              <Info label="Ghi chú" value={d.order.note} />
            </dl>
            <OrderLinesView lines={d.order.lines} amounts={d.order.amounts} />
            <p className="text-sm">Tạo, sửa và đổi trạng thái đơn ở <Link to="/orders/sales" className="font-medium text-brand-600 underline">Đơn sỉ &amp; nội bộ</Link>.</p>
          </>
        )}
      </div>
    </Drawer>
  )
}

function Info({ label, value }: { label: string; value: string }) {
  return <div className="flex gap-2"><dt className="w-36 shrink-0 text-ink-500">{label}</dt><dd className="min-w-0 break-words">{value || '—'}</dd></div>
}
