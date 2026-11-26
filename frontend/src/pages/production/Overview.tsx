// "Tổng quan sản xuất": what needs reordering, what workshops still owe and what is late.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bars, FlagBadge } from '../../components/production-parts'
import { Card, Empty, ErrorBox, Field, PageHeader, Spinner, Stat } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

interface Dashboard {
  metrics: { products: number; skus: number; stock: number; stock_unknown: number; suggested: number; critical: number; placed: number; received: number; pending: number; pending_orders: number; overdue_orders: number }
  priority: { id: number; sku: string; color: string; size: string; need: number; flag: string; flag_label: string }[]
  overdue: { id: string; code: string; supplier: string; delivery: string; pending: number }[]
  options: { skus: string[]; suppliers: string[] }
}

export default function ProductionOverview() {
  const [f, setF] = useState({ sku: '', supplier: '', date_from: '', date_to: '' })
  const q = useQuery({ queryKey: ['production', 'dashboard', f], queryFn: () => get<Dashboard>('/production/dashboard', f), placeholderData: keepPreviousData })
  const d = q.data
  return (
    <>
      <PageHeader title="Tổng quan sản xuất" subtitle="Nhu cầu gối hàng, tiến độ xưởng và những việc cần ưu tiên." />
      <div className="space-y-4">
        <Card>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Mã sản phẩm"><select value={f.sku} onChange={(e) => setF({ ...f, sku: e.target.value })}><option value="">Tất cả mã</option>{d?.options.skus.map((s) => <option key={s}>{s}</option>)}</select></Field>
            <Field label="Nhà xưởng"><select value={f.supplier} onChange={(e) => setF({ ...f, supplier: e.target.value })}><option value="">Tất cả xưởng</option>{d?.options.suppliers.map((s) => <option key={s}>{s}</option>)}</select></Field>
            <Field label="Lập lệnh từ ngày"><input type="date" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} /></Field>
            <Field label="Đến ngày"><input type="date" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} /></Field>
          </div>
        </Card>
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.isLoading && <Spinner />}
        {d && (
          <>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label="Chỉ số sản xuất">
              <Stat label="Mã / SKU" value={`${d.metrics.products} / ${d.metrics.skus}`} sub="Danh mục đang quản lý" />
              <Stat label="Tồn đã khai báo" value={fmtNum(d.metrics.stock)} sub={`${d.metrics.stock_unknown} SKU chưa nhập tồn`} />
              <Stat label="Đề xuất gối hàng" value={fmtNum(d.metrics.suggested)} sub="Theo chính sách và vòng đời" />
              <Stat label="SKU cấp bách" value={d.metrics.critical} tone={d.metrics.critical ? 'bad' : 'neutral'} />
              <Stat label="Tổng đặt xưởng" value={fmtNum(d.metrics.placed)} sub="Lệnh theo bộ lọc" />
              <Stat label="Đã nhận theo lệnh" value={fmtNum(d.metrics.received)} sub="Không tự cộng vào tồn kho" />
              <Stat label="Xưởng còn nợ" value={fmtNum(d.metrics.pending)} sub={`${d.metrics.pending_orders} lệnh chưa giao đủ`} />
              <Stat label="Lệnh quá hạn" value={d.metrics.overdue_orders} tone={d.metrics.overdue_orders ? 'bad' : 'neutral'} sub="Còn chờ và đã quá ngày hẹn" />
            </section>
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Ưu tiên gối hàng" actions={<Link className="text-sm font-semibold text-brand-700" to="/production">Mở dự kiến sản xuất →</Link>}>
                {d.priority.length === 0 ? <Empty>Không có SKU nào cần gối. Hãy nhập SKU, số bán và tồn để lập kế hoạch.</Empty> : (
                  <>
                    <Bars rows={d.priority.map((p) => ({ key: String(p.id), label: `${p.sku} · ${p.color} · ${p.size}`, value: p.need }))} />
                    <div className="mt-2 flex flex-wrap gap-1">{d.priority.map((p) => <FlagBadge key={p.id} forecast={p} />)}</div>
                  </>
                )}
              </Card>
              <Card title="Cảnh báo giao hàng">
                {d.overdue.length === 0 ? <Empty>Không có lệnh quá hạn trong phạm vi đang xem.</Empty> : (
                  <ul className="divide-y divide-ink-100 text-sm">{d.overdue.map((o) => <li key={o.id} className="flex flex-wrap justify-between gap-2 py-2"><span><Link className="font-semibold text-brand-700 underline" to={`/production/history?order=${o.id}`}>{o.code}</Link> · {o.supplier} · hẹn {fmtDate(o.delivery)}</span><b className="num">{fmtNum(o.pending)} sp</b></li>)}</ul>
                )}
              </Card>
            </div>
            <p className="text-xs text-ink-500">Bộ lọc ngày / xưởng áp dụng cho lệnh; tồn và đề xuất là số hiện tại (lọc theo mã).</p>
          </>
        )}
      </div>
    </>
  )
}
