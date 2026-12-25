// Settlement of the linked TikTok Shop (through TikToday), for looking at only: nothing is written to the books.
import { useMutation } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { get } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { Badge, Button, Empty, ErrorBox, Modal, Notice, Stat, Table, Td } from './ui'
import { NoTikTokShop } from './tiktok-shops'

interface Money { revenue: number; fee: number; shipping: number; adjustment: number; settlement: number }
interface Statement extends Money { id: string; date: string; status: string }
interface Shop {
  id: string; name: string; error: string; complete: boolean; statements: Statement[]
  unsettled: { count: number; revenue: number; fee: number; settlement: number }
}
interface Result { shops: Shop[]; quota_left: string | null }
interface Transaction extends Money { type: string; order_id: string; date: string; seller_discount: number; fees: { name: string; amount: number }[] }
interface Detail { transactions: Transaction[]; complete: boolean; quota_left: string | null }

const TYPE: Record<string, string> = { ORDER: 'Đơn hàng', GMV_PAYMENT_FOR_ADS: 'Trừ tiền quảng cáo' }
const STATUS: Record<string, string> = { SETTLED: 'Đã quyết toán', PAID: 'Đã trả', PROCESSING: 'Đang xử lý', FAILED: 'Lỗi' }
const sum = (rows: Statement[], key: keyof Money) => rows.reduce((n, r) => n + r[key], 0)

function Lines({ rows }: { rows: Transaction[] }) {
  return (
    <ul className="space-y-2">
      {rows.map((t, i) => (
        <li key={i}>
          <div className="font-semibold">{TYPE[t.type] ?? t.type}{t.order_id && ` · ${t.order_id}`} <span className="font-normal text-ink-500">({fmtDate(t.date)})</span></div>
          <div className="text-ink-700">
            Doanh thu {fmtNum(t.revenue)}{t.seller_discount ? ` (đã trừ shop giảm ${fmtNum(Math.abs(t.seller_discount))})` : ''}
            {t.fees.map((f) => ` · ${f.name} ${fmtNum(f.amount)}`).join('')}
            {t.shipping ? ` · Vận chuyển ${fmtNum(t.shipping)}` : ''}{t.adjustment ? ` · Điều chỉnh ${fmtNum(t.adjustment)}` : ''}
            {' · '}<b>Thực nhận {fmtNum(t.settlement)}</b>
          </div>
        </li>
      ))}
    </ul>
  )
}

export function TikTokSettlementModal({ onClose }: { onClose: () => void }) {
  const [open, setOpen] = useState('')
  const [details, setDetails] = useState<Record<string, Detail>>({}) // kept: each look costs quota
  const load = useMutation({ mutationFn: () => get<Result>('/tiktok-shop/statements') })
  const detail = useMutation({
    mutationFn: (v: { shop: string; statement: string }) => get<Detail>(`/tiktok-shop/statements/${v.statement}`, { shop_id: v.shop }),
    onSuccess: (r, v) => setDetails((d) => ({ ...d, [v.statement]: r })),
  })
  const toggle = (shop: string, statement: string) => {
    const next = open === statement ? '' : statement
    setOpen(next)
    detail.reset()
    if (next && !details[next]) detail.mutate({ shop, statement })
  }
  const data = load.data
  const quota = detail.data?.quota_left ?? data?.quota_left
  return (
    <Modal open wide title="Quyết toán TikTok Shop (xem thử)" onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      <div className="space-y-3 text-sm">
        <Notice tone="info">Số do TikTok Shop trả qua TikToday (bên thứ ba), đơn vị đồng. <b>Không ghi vào sổ</b>, không theo bộ lọc kỳ, và chưa phải bằng chứng tiền đã vào ngân hàng.</Notice>
        <Button loading={load.isPending} onClick={() => load.mutate()}>Lấy sao kê</Button>
        <ErrorBox error={load.error} />
        {data && data.shops.length === 0 && <NoTikTokShop />}
        {data?.shops.map((s) => (
          s.error ? <Notice key={s.id} tone="warning"><b>{s.name}</b>: không lấy được sao kê. {s.error}</Notice> : (
          <section key={s.id} className="space-y-3">
            <h3 className="font-semibold">{s.name} · {fmtNum(s.statements.length)} sao kê</h3>
            {!s.complete && <Notice tone="warning">Còn sao kê cũ hơn chưa lấy: các tổng dưới đây chỉ tính phần đang hiển thị.</Notice>}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Stat label="Doanh thu" value={fmtNum(sum(s.statements, 'revenue'))} />
              <Stat label="Phí sàn" value={fmtNum(sum(s.statements, 'fee'))} />
              <Stat label="Điều chỉnh" value={fmtNum(sum(s.statements, 'adjustment'))} />
              <Stat label="Thực nhận" value={fmtNum(sum(s.statements, 'settlement'))} />
            </div>
            <p className="text-ink-500">Chờ quyết toán: {s.unsettled.count ? `${fmtNum(s.unsettled.count)} giao dịch, ước tính nhận ${fmtNum(s.unsettled.settlement)}` : 'không có khoản nào'}.</p>
            {s.statements.length === 0 ? <Empty>Shop chưa có sao kê.</Empty> : (
              <Table head={[{ label: 'Ngày' }, { label: 'Doanh thu', right: true }, { label: 'Phí sàn', right: true }, { label: 'Ship, điều chỉnh', right: true }, { label: 'Thực nhận', right: true }]}>
                {s.statements.map((st) => (
                  <Fragment key={st.id}>
                    <tr>
                      <Td>{fmtDate(st.date)}
                        <div className="flex flex-wrap items-center gap-1"><Badge tone={st.status === 'FAILED' ? 'amber' : 'green'}>{STATUS[st.status] ?? st.status}</Badge>
                          <Button size="sm" variant="ghost" aria-expanded={open === st.id} onClick={() => toggle(s.id, st.id)}>{open === st.id ? 'Thu gọn' : 'Chi tiết'}</Button></div>
                      </Td>
                      <Td right>{fmtNum(st.revenue)}</Td><Td right>{fmtNum(st.fee)}</Td><Td right>{fmtNum(st.shipping + st.adjustment)}</Td>
                      <Td right className="font-semibold">{fmtNum(st.settlement)}</Td>
                    </tr>
                    {open === st.id && (
                      <tr className="bg-ink-50"><td colSpan={5} className="whitespace-normal px-4 py-3">
                        {detail.isPending && <span className="text-ink-500">Đang lấy…</span>}
                        <ErrorBox error={detail.error} />
                        {details[st.id] && <Lines rows={details[st.id].transactions} />}
                        {details[st.id] && !details[st.id].complete && <p className="mt-2 text-ink-500">Chỉ hiển thị 100 giao dịch đầu.</p>}
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </Table>
            )}
          </section>
          )
        ))}
        {quota != null && <p className="text-xs text-ink-500">Hạn mức TikToday còn lại: {quota} lượt. Mỗi lần mở chi tiết tốn 1 lượt.</p>}
      </div>
    </Modal>
  )
}
