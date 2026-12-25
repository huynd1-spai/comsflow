import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { TikTokSettlementModal } from '../../components/tiktok-settlement'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'
import { useKept } from '../../lib/kept'

interface Reconcile {
  source: string
  payout_rows: number
  bank_rows: number
  settlement_rows: number
  matched: { payout: string; bank: string; amount: number; payout_date: string | null; bank_date: string | null }[]
  payout_unmatched: { key: string; amount?: number; date?: string | null; reason: string }[]
  bank_unmatched: { key: string; amount: number | null; date: string | null }[]
  note: string
}

export default function ReconcilePage() {
  const { from, to } = usePeriod()
  const [source, setSource] = useKept<'tiktok' | 'shopee'>('ReconcilePage.source', 'tiktok')
  const q = useQuery({ queryKey: ['reconcile', source, from, to], queryFn: () => get<Reconcile>('/reconcile', { date_from: from, date_to: to, source }) })
  const r = q.data
  const [tiktok, setTiktok] = useState(false)
  const shop = useQuery({ queryKey: ['tiktok-shop', 'status'], queryFn: () => get<{ ready: boolean }>('/tiktok-shop/status') })
  const noData = !!r && r.payout_rows === 0 && r.bank_rows === 0

  return (
    <>
      <PageHeader title="Đối soát" subtitle="Ghép khoản rút tiền (payout) của sàn với sao kê ngân hàng trong kỳ đang chọn."
        actions={shop.data?.ready ? <Button variant="secondary" onClick={() => setTiktok(true)}>Xem quyết toán TikTok Shop</Button> : undefined} />
      {tiktok && <TikTokSettlementModal onClose={() => setTiktok(false)} />}
      <div className="space-y-6">
        <Notice tone="warning">
          <b>{r?.note ?? 'P&L tạm tính và P&L nhập tay không phải bằng chứng tiền đã về; chỉ payout/ngân hàng thực tế mới xác nhận.'}</b>
        </Notice>
        <Card title="Cách đối soát">
          <ol className="list-decimal space-y-1 pl-5 text-sm text-ink-700">
            <li>Vào <Link to="/finance/imports" className="font-medium text-brand-600 underline">Trung tâm dữ liệu</Link>, nhập file <b>Đối soát - Rút tiền (payout)</b> và chọn kênh nguồn TikTok hoặc Shopee.</li>
            <li>Nhập thêm file <b>Đối soát - Sao kê ngân hàng</b> (và, nếu có, <b>Giao dịch quyết toán</b>).</li>
            <li>Quay lại đây: khoản payout được ghép với dòng sao kê có <b>cùng số tiền</b> và chênh lệch không quá <b>3 ngày</b>.</li>
          </ol>
        </Card>
        <div className="max-w-xs">
          <Field label="Kênh payout">
            <select value={source} onChange={(e) => setSource(e.target.value as 'tiktok' | 'shopee')}><option value="tiktok">TikTok Shop</option><option value="shopee">Shopee</option></select>
          </Field>
        </div>
        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {r && noData && <Empty>Chưa có dữ liệu payout hoặc sao kê cho {fmtDate(from)} → {fmtDate(to)}. <Link to="/finance/imports" className="font-medium text-brand-600 underline">Nhập file đối soát</Link>.</Empty>}
        {r && !noData && (
          <>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
              <Stat label="Dòng payout" value={fmtNum(r.payout_rows)} />
              <Stat label="Dòng sao kê" value={fmtNum(r.bank_rows)} />
              <Stat label="Giao dịch quyết toán" value={fmtNum(r.settlement_rows)} />
              <Stat label="Đã khớp" value={fmtNum(r.matched.length)} tone="good" />
              <Stat label="Chưa khớp" value={fmtNum(r.payout_unmatched.length + r.bank_unmatched.length)} tone={r.payout_unmatched.length + r.bank_unmatched.length ? 'bad' : 'neutral'} sub={`${fmtNum(r.payout_unmatched.length)} payout · ${fmtNum(r.bank_unmatched.length)} sao kê`} />
            </div>
            <Card title={`Đã khớp (${r.matched.length})`} padded={false}>
              {r.matched.length === 0 ? <div className="p-4"><Empty>Chưa có khoản nào khớp.</Empty></div> : (
                <Table head={[{ label: 'Ngày payout' }, { label: 'Ngày ngân hàng' }, { label: 'Số tiền', right: true }, { label: 'Kết quả' }]}>
                  {r.matched.map((m, i) => <tr key={i}><Td className="whitespace-nowrap">{fmtDate(m.payout_date)}</Td><Td className="whitespace-nowrap">{fmtDate(m.bank_date)}</Td><Td right>{fmtNum(m.amount)}</Td><Td><Badge tone="green">Khớp</Badge></Td></tr>)}
                </Table>
              )}
            </Card>
            <div className="grid gap-5 lg:grid-cols-2">
              <Card title={`Payout chưa khớp ngân hàng (${r.payout_unmatched.length})`} padded={false}>
                {r.payout_unmatched.length === 0 ? <div className="p-4"><Empty>Không có.</Empty></div> : (
                  <Table head={[{ label: 'Ngày' }, { label: 'Số tiền', right: true }, { label: 'Lý do' }]}>
                    {r.payout_unmatched.map((p, i) => <tr key={i} className="bg-amber-50/50"><Td className="whitespace-nowrap">{fmtDate(p.date)}</Td><Td right>{p.amount == null ? '—' : fmtNum(p.amount)}</Td><Td>{p.reason}</Td></tr>)}
                  </Table>
                )}
              </Card>
              <Card title={`Dòng sao kê chưa khớp payout (${r.bank_unmatched.length})`} padded={false}>
                {r.bank_unmatched.length === 0 ? <div className="p-4"><Empty>Không có.</Empty></div> : (
                  <>
                    <Table head={[{ label: 'Ngày' }, { label: 'Số tiền', right: true }]}>
                      {r.bank_unmatched.map((b, i) => <tr key={i}><Td className="whitespace-nowrap">{fmtDate(b.date)}</Td><Td right>{b.amount == null ? '—' : fmtNum(b.amount)}</Td></tr>)}
                    </Table>
                    {r.bank_unmatched.length >= 200 && <p className="px-4 pb-3 text-xs text-ink-500">Chỉ hiển thị 200 dòng đầu.</p>}
                  </>
                )}
              </Card>
            </div>
            <p className="text-xs text-ink-500">Sao kê ngân hàng chung cho mọi kênh nên có thể có dòng không liên quan đến {source === 'tiktok' ? 'TikTok' : 'Shopee'}.</p>
          </>
        )}
      </div>
    </>
  )
}
