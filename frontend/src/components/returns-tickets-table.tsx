// Result list of "Xử lý hậu mãi": a table from md up, cards on a phone (no sideways scrolling of the page).
import { fmtNum, fmtStamp, fmtVnd } from '../lib/format'
import { STATUS_TONE, type Ticket } from './returns-tickets-model'
import { Badge, Button, CopyButton, Table, Td } from './ui'

const HIDDEN = <span className="text-ink-300" title="Ẩn theo quyền của bạn">••••••</span>

const Code = ({ value, label, onOpen, prefix }: { value: string; label: string; onOpen?: () => void; prefix?: string }) => value ? (
  <span className="inline-flex max-w-full items-center gap-0.5">
    {onOpen ? <button type="button" onClick={onOpen} className="num whitespace-nowrap text-left font-semibold text-brand-700 underline decoration-brand-200 underline-offset-2">{value}</button>
      : <span className="num break-all text-xs text-ink-500">{prefix}{value}</span>}
    <CopyButton value={value} label={label} />
  </span>
) : <span className="text-xs text-ink-500">Chưa có mã đơn</span>

function Bank({ t }: { t: Ticket }) {
  if (t.personal_masked) return HIDDEN
  return (
    <div className="text-sm">
      <div>{t.bank_name || <span className="text-ink-500">Chưa có ngân hàng</span>}</div>
      <b className="num tracking-wide">{t.bank_account_masked ?? 'Chưa có STK'}</b>
      <div className="text-xs text-ink-500">{t.account_holder || 'Chưa có tên chủ tài khoản'}</div>
    </div>
  )
}

export function TicketTable({ items, onOpen }: { items: Ticket[]; onOpen: (t: Ticket) => void }) {
  return (
    <>
      <div className="max-md:hidden">
        <Table head={[{ label: 'Phiếu / mã đơn' }, { label: 'Khách / sản phẩm' }, { label: 'Phân loại & lý do' }, { label: 'Số tiền / trạng thái' }, { label: 'Thông tin nhận tiền' }, { label: 'Tạo lúc / phụ trách' }, { label: '' }]}>
          {items.map((t) => (
            <tr key={t.id} className="align-top">
              <Td><div className="space-y-1"><Code value={t.ticket_id} label="mã phiếu" onOpen={() => onOpen(t)} /><div><Code value={t.order_id} label="mã đơn hàng" prefix="Đơn " /></div></div></Td>
              <Td>
                <b>{t.customer_name ?? HIDDEN}</b>
                {t.customer_phone && <div className="text-xs text-ink-500">{t.customer_phone}</div>}
                <div className="mt-1 break-all">{t.product_code || <span className="text-ink-500">Chưa có mã sản phẩm</span>}</div>
                <div className="text-xs text-ink-500">{t.product_name}</div><div className="text-xs text-ink-500">Số lượng: {fmtNum(t.quantity)}</div>
              </Td>
              <Td><Badge tone="amber" icon={false}>{t.category_name}</Badge><div className="mt-1 text-[13px]">{t.reason_name}</div></Td>
              <Td><b className="num whitespace-nowrap">{fmtVnd(t.refund_amount)}</b><div className="mt-1"><Badge tone={STATUS_TONE[t.status] ?? 'gray'}>{t.status}</Badge></div></Td>
              <Td><Bank t={t} /></Td>
              <Td className="whitespace-nowrap text-[13px]">{fmtStamp(t.created_at)}<div className="text-xs text-ink-500">{t.assigned_to_name || 'Chưa phân công'}</div></Td>
              <Td><Button size="sm" variant="secondary" className="whitespace-nowrap" onClick={() => onOpen(t)}>Mở / cập nhật</Button></Td>
            </tr>
          ))}
        </Table>
      </div>
      <ul className="divide-y divide-ink-100 md:hidden" aria-label="Danh sách phiếu hậu mãi">
        {items.map((t) => (
          <li key={t.id} className="space-y-2 px-4 py-4">
            <div className="flex flex-wrap items-start justify-between gap-2"><Code value={t.ticket_id} label="mã phiếu" onOpen={() => onOpen(t)} /><Badge tone={STATUS_TONE[t.status] ?? 'gray'}>{t.status}</Badge></div>
            <Code value={t.order_id} label="mã đơn hàng" prefix="Đơn " />
            <h3 className="break-words font-semibold text-ink-900">{t.customer_name ?? HIDDEN}</h3>
            <p className="break-words text-sm text-ink-700">{[t.product_code, t.product_name].filter(Boolean).join(' · ')}</p>
            <div className="flex flex-wrap items-center gap-2 text-[13px]"><Badge tone="amber" icon={false}>{t.category_name}</Badge><span>{t.reason_name}</span></div>
            <b className="num block text-xl">{fmtVnd(t.refund_amount)}</b>
            <div className="text-sm">{t.personal_masked ? HIDDEN : <>{t.bank_name || 'Chưa có ngân hàng'} · <span className="num">{t.bank_account_masked ?? 'Chưa có STK'}</span></>}</div>
            <div className="text-xs text-ink-500">{fmtStamp(t.created_at)} · {t.assigned_to_name || 'Chưa phân công'}</div>
            <Button variant="secondary" className="w-full" onClick={() => onOpen(t)}>Mở / cập nhật phiếu</Button>
          </li>
        ))}
      </ul>
    </>
  )
}
