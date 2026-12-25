// After a delivery is confirmed: what is still missing or in excess per code / colour / size, ready to send to the workshop.
import { Copy, Download, Printer } from 'lucide-react'
import { useMemo } from 'react'
import { downloadCsv, esc, printDocument } from '../lib/print'
import { fmtDate, fmtNum } from '../lib/format'
import { SIZES, type Order } from './production-model'
import { Badge, Button, Card, Table, Td, toast } from './ui'

interface Row { order: string; supplier: string; sku: string; color: string; size: string; ordered: number; received: number; missing: number; excess: number }

export function ShortagePanel({ orders, title = 'Đối chiếu thiếu / đủ theo hàng thực về', receivedAt }: { orders: Order[]; title?: string; receivedAt?: string }) {
  const rows = useMemo<Row[]>(() => orders.flatMap((o) => o.lines.map((l) => ({
    order: o.code, supplier: o.supplier, sku: l.sku, color: l.color, size: l.size, ordered: l.qty, received: l.received,
    missing: o.cancelled ? 0 : Math.max(0, l.qty - l.received), excess: Math.max(0, l.received - l.qty),
  }))).sort((a, b) => a.order.localeCompare(b.order) || a.sku.localeCompare(b.sku) || a.color.localeCompare(b.color) || SIZES.indexOf(a.size as never) - SIZES.indexOf(b.size as never)), [orders])
  const sum = (f: (r: Row) => number) => rows.reduce((n, r) => n + f(r), 0)
  const status = (r: Row) => (r.missing > 0 ? 'Thiếu' : r.excess > 0 ? 'Dư' : 'Đủ')
  const heading = ['Lệnh', 'Mã', 'Màu', 'Size', 'Đặt', 'Đã nhận', 'Thiếu', 'Dư', 'Tình trạng']
  const asRows = rows.map((r) => [r.order, r.sku, r.color, r.size, r.ordered, r.received, r.missing, r.excess, status(r)])
  const suppliers = [...new Set(rows.map((r) => r.supplier).filter(Boolean))].join(', ')

  const copy = async () => {
    const text = [heading.join('\t'), ...asRows.map((r) => r.join('\t'))].join('\n')
    try { await navigator.clipboard.writeText(text); toast.success('Đã sao chép bảng. Dán vào Zalo hoặc Excel để gửi xưởng.') } catch { toast.error('Không sao chép được. Hãy dùng nút In hoặc Tải CSV.') }
  }
  const print = () => printDocument('Đối chiếu thiếu đủ hàng về', `<h1>ĐỐI CHIẾU THIẾU / ĐỦ HÀNG VỀ</h1><p style="text-align:center">${esc(suppliers)}${receivedAt ? ` · Ngày hàng về ${esc(fmtDate(receivedAt))}` : ''}</p>
<table><tr>${heading.map((h, i) => `<th class="${i > 3 && i < 8 ? 'n' : ''}">${h}</th>`).join('')}</tr>${rows.map((r) => `<tr><td>${esc(r.order)}</td><td>${esc(r.sku)}</td><td>${esc(r.color)}</td><td>${esc(r.size)}</td><td class="n">${r.ordered}</td><td class="n">${r.received}</td><td class="n ${r.missing ? 'short' : ''}">${r.missing}</td><td class="n ${r.excess ? 'over' : ''}">${r.excess}</td><td>${status(r)}</td></tr>`).join('')}</table>
<p>Tổng đặt ${sum((r) => r.ordered)} · Đã nhận ${sum((r) => r.received)} · Còn thiếu <b>${sum((r) => r.missing)}</b> · Giao dư ${sum((r) => r.excess)}</p><p class="muted">Số đã nhận là số thực về cộng dồn của lệnh, chưa phải đạt QC.</p>`)

  if (!rows.length) return null
  return (
    <Card title={title} description="Số đã nhận là số thực về cộng dồn của lệnh, chưa phải đạt QC."
      actions={<><Button type="button" size="sm" variant="secondary" onClick={copy}><Copy className="h-3.5 w-3.5" />Sao chép</Button>
        <Button type="button" size="sm" variant="secondary" onClick={() => downloadCsv('doi-chieu-thieu-du.csv', [heading, ...asRows])}><Download className="h-3.5 w-3.5" />Tải CSV</Button>
        <Button type="button" size="sm" variant="secondary" onClick={print}><Printer className="h-3.5 w-3.5" />In / lưu PDF</Button></>} padded={false}>
      <div className="flex flex-wrap gap-2 px-5 pt-4 text-sm">
        <Badge tone="gray" icon={false}>Đặt {fmtNum(sum((r) => r.ordered))}</Badge><Badge tone="green" icon={false}>Đã nhận {fmtNum(sum((r) => r.received))}</Badge>
        <Badge tone={sum((r) => r.missing) ? 'red' : 'green'}>Còn thiếu {fmtNum(sum((r) => r.missing))}</Badge><Badge tone={sum((r) => r.excess) ? 'blue' : 'gray'} icon={false}>Giao dư {fmtNum(sum((r) => r.excess))}</Badge>
      </div>
      <Table paginate unit="dòng" pageParam="short" head={[{ label: 'Lệnh' }, { label: 'Mã · màu · size' }, { label: 'Đặt', right: true }, { label: 'Đã nhận', right: true }, { label: 'Thiếu', right: true }, { label: 'Dư', right: true }, { label: 'Tình trạng' }]}>
        {rows.map((r, i) => (
          <tr key={i}>
            <Td className="whitespace-nowrap">{r.order}</Td><Td>{r.sku} · {r.color} · {r.size}</Td><Td right>{fmtNum(r.ordered)}</Td><Td right>{fmtNum(r.received)}</Td>
            <Td right className={r.missing ? 'font-semibold text-danger' : ''}>{fmtNum(r.missing)}</Td><Td right className={r.excess ? 'font-semibold text-info' : ''}>{fmtNum(r.excess)}</Td>
            <Td><Badge tone={r.missing ? 'red' : r.excess ? 'blue' : 'green'}>{status(r)}</Badge></Td>
          </tr>
        ))}
      </Table>
    </Card>
  )
}
