import { useQuery } from '@tanstack/react-query'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { PAY_KIND_LABEL, fmtRoi, monthLabel, type BudgetReport } from '../../components/marketing-model'
import { BudgetBar, StatusTag } from '../../components/marketing-ui'
import { Badge, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { usePeriod } from '../../context/PeriodContext'
import { get } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

export default function Budget() {
  const { from, to } = usePeriod()
  const financeAccess = !!useAuth().workspace?.finance_access
  const q = useQuery({ queryKey: ['marketing', 'budget', from, to], queryFn: () => get<BudgetReport>('/marketing/budget', { date_from: from, date_to: to }) })
  const d = q.data
  const camps = d?.campaigns ?? []
  const budgetTotal = camps.filter((c) => c.status !== 'closed').reduce((a, c) => a + c.budget, 0)
  const committedTotal = camps.filter((c) => c.status !== 'closed').reduce((a, c) => a + c.committed, 0)
  const chart = (d?.months ?? []).map((m) => ({ name: monthLabel(m.month), 'Ngân sách': m.budget, 'Cam kết': m.committed, 'Đã chi': m.spent }))

  return (
    <>
      <PageHeader title="Ngân sách & chi phí" subtitle="Ngân sách chiến dịch so với cam kết (phí cố định) và số đã chi thực tế trong kỳ đang chọn." />
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && (
        <div className="space-y-5">
          {d.warnings.map((w) => <Notice key={w} tone="danger">{w}</Notice>)}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Chi phí Marketing đã chi (trong kỳ)" value={fmtVnd(d.marketing_cost.total)} sub={`${d.marketing_cost.payments} khoản đã trả, đã trừ hoàn lại`} />
            <Stat label="Ngân sách chiến dịch đang mở" value={fmtVnd(budgetTotal)} />
            <Stat label="Cam kết (phí cố định)" value={fmtVnd(committedTotal)} tone={budgetTotal > 0 && committedTotal > budgetTotal ? 'bad' : undefined} sub={budgetTotal ? `${fmtNum(budgetTotal - committedTotal)} ₫ còn lại` : undefined} />
            <Stat label="Chiến dịch vượt ngân sách" value={String(camps.filter((c) => c.over_budget && c.status !== 'closed').length)} tone={d.warnings.length ? 'bad' : 'good'} />
          </div>

          <Card title="Chi phí Marketing để ghi nhận ở Tài chính">
            <div className="space-y-2 text-sm">
              <p>Số đã chi trong kỳ: <strong className="num">{fmtVnd(d.marketing_cost.total)}</strong> ({Object.entries(d.marketing_cost.by_kind).filter(([, v]) => v > 0).map(([k, v]) => `${PAY_KIND_LABEL[k]} ${fmtNum(v)}`).join(' · ') || 'chưa có khoản nào'}).</p>
              <Notice tone="info">{d.marketing_cost.hint}{' '}{financeAccess ? <Link to="/finance/expenses" className="font-medium underline">Mở Tài chính &gt; Chi phí</Link> : 'Chỉ Owner/Admin mới vào được Tài chính.'}</Notice>
            </div>
          </Card>

          <Card title="Ngân sách theo chiến dịch" padded={false}>
            {camps.length === 0 ? <div className="p-4"><Empty>Chưa có chiến dịch trong kỳ.</Empty></div> : (
              <Table head={[{ label: 'Chiến dịch' }, { label: 'Thời gian' }, { label: 'Ngân sách', right: true }, { label: 'Cam kết', right: true }, { label: 'Đã chi', right: true }, { label: 'Còn lại (theo cam kết)', right: true }, { label: 'Mức dùng' }, { label: 'GMV (nhập)', right: true }, { label: 'ROI', right: true }, { label: 'Giá vốn mẫu', right: true }]}>
                {camps.map((c) => (
                  <tr key={c.id}>
                    <Td><div className="font-medium">{c.code}</div><div className="flex items-center gap-1 text-xs text-ink-500"><StatusTag kind="campaign" value={c.status} />{c.over_budget && <Badge tone="red">Vượt</Badge>}</div></Td>
                    <Td>{fmtDate(c.start_date)} – {fmtDate(c.end_date)}</Td>
                    <Td right>{c.has_budget ? fmtNum(c.budget) : 'Chưa đặt'}</Td><Td right>{fmtNum(c.committed)}</Td><Td right>{fmtNum(c.spent)}</Td>
                    <Td right className={c.remaining != null && c.remaining < 0 ? 'text-rose-600' : ''}>{c.remaining == null ? '—' : fmtNum(c.remaining)}</Td>
                    <Td className="min-w-[8rem]">{c.has_budget ? <BudgetBar used={c.used_pct} over={c.over_budget} /> : '—'}</Td>
                    <Td right>{fmtNum(c.gmv)}</Td><Td right>{fmtRoi(c.roi)}</Td><Td right>{fmtNum(c.sample_cost ?? 0)}</Td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>

          <Card title="Theo tháng: ngân sách (phân bổ) so với cam kết và đã chi">
            {chart.length === 0 ? <Empty>Không có dữ liệu.</Empty> : (
              <div className="h-72" role="img" aria-label="Biểu đồ ngân sách, cam kết và đã chi theo tháng">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chart}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="name" /><YAxis tickFormatter={(v: number) => (v >= 1e6 ? `${Math.round(v / 1e6)}tr` : String(v))} width={48} />
                    <Tooltip formatter={(v) => fmtVnd(Number(v))} /><Legend />
                    <Bar dataKey="Ngân sách" fill="#aab4c5" /><Bar dataKey="Cam kết" fill="#eb690b" /><Bar dataKey="Đã chi" fill="#545454" /></BarChart>
                </ResponsiveContainer>
              </div>
            )}
            <div className="mt-3 overflow-x-auto"><Table head={[{ label: 'Tháng' }, { label: 'Ngân sách', right: true }, { label: 'Cam kết', right: true }, { label: 'Đã chi', right: true }]}>
              {d.months.map((m) => <tr key={m.month}><Td>{monthLabel(m.month)}</Td><Td right>{fmtNum(m.budget)}</Td><Td right>{fmtNum(m.committed)}</Td><Td right>{fmtNum(m.spent)}</Td></tr>)}
            </Table></div>
          </Card>

          <div className="grid gap-5 xl:grid-cols-2">
            {([['Theo agency', d.by_agency], ['Theo KOC', d.by_koc]] as const).map(([title, rows]) => (
              <Card key={title} title={title} padded={false}>
                {rows.length === 0 ? <div className="p-4"><Empty>Chưa có dữ liệu trong kỳ.</Empty></div> : (
                  <Table head={[{ label: title === 'Theo KOC' ? 'KOC' : 'Agency' }, { label: 'Cam kết', right: true }, { label: 'Đã chi', right: true }]}>
                    {rows.map((r) => <tr key={r.key}><Td>{r.name}</Td><Td right>{fmtNum(r.committed)}</Td><Td right>{fmtNum(r.spent)}</Td></tr>)}
                  </Table>
                )}
              </Card>
            ))}
          </div>
          <ul className="list-disc space-y-0.5 pl-5 text-xs text-ink-500">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </div>
      )}
    </>
  )
}
