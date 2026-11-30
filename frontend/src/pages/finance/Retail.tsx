import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, Download, Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Stat, Table, Td, ActionMenu, CopyButton } from '../../components/ui'
import { RetailOrderForm } from '../../components/retail-order-form'
import {
  downloadText, ordersToCsv, STATUS_LABEL, STATUS_TONE,
  type OrderStatus, type RetailOrder, type RetailSummary,
} from '../../components/retail-model'
import { usePeriod } from '../../context/PeriodContext'
import { del, get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd, profitClass } from '../../lib/format'
import { Flash } from '../../components/marketing-ui'
import { useListState } from '../../lib/listState'

type Tab = 'orders' | 'daily' | 'products'
type FormTarget = { order: RetailOrder | null } | null

export default function RetailPage() {
  const { from, to } = usePeriod()
  const qc = useQueryClient()
  const [kept, keep] = useListState({ tab: 'orders', status: '', q: '' })
  const tab = kept.tab as Tab
  const status = kept.status as '' | OrderStatus
  const q = kept.q
  const setTab = (v: Tab) => keep({ tab: v })
  const setStatus = (v: '' | OrderStatus) => keep({ status: v })
  const [search, setSearch] = useState(q)
  const [form, setForm] = useState<FormTarget>(null)
  const [cancelTarget, setCancelTarget] = useState<RetailOrder | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<RetailOrder | null>(null)
  const [flash, setFlash] = useState<{ tone: 'success' | 'warning'; text: string }[]>([])

  useEffect(() => {
    const t = window.setTimeout(() => { if (search.trim() !== q) keep({ q: search.trim() }) }, 300)
    return () => window.clearTimeout(t)
  }, [search])

  // KPI depend on the period only, never on the search box or the status filter (PRD section 6).
  const summary = useQuery({ queryKey: ['retail', 'summary', from, to], queryFn: () => get<RetailSummary>('/retail/summary', { date_from: from, date_to: to }) })
  const orders = useQuery({
    queryKey: ['retail', 'orders', from, to, status, q],
    queryFn: () => get<RetailOrder[]>('/retail/orders', { date_from: from, date_to: to, status: status || undefined, q: q || undefined, limit: 1000 }),
  })

  const refresh = () => {
    for (const k of ['retail', 'overview', 'pnl', 'alerts', 'reports']) void qc.invalidateQueries({ queryKey: [k] })
  }

  const cancel = useMutation({
    mutationFn: (o: RetailOrder) => post<RetailOrder>(`/retail/orders/${o.id}/cancel`, { version: o.version }),
    onSuccess: (o) => { setCancelTarget(null); setFlash([{ tone: 'success', text: `Đã hủy đơn ${o.number}. Đơn được giữ lại để đối chiếu và không còn tính vào P&L; hệ thống không tạo hoàn tiền.` }]); refresh() },
  })
  const remove = useMutation({
    mutationFn: (o: RetailOrder) => del(`/retail/orders/${o.id}`),
    onSuccess: (_r, o) => { setDeleteTarget(null); setFlash([{ tone: 'success', text: `Đã xóa đơn nháp ${o.number}.` }]); refresh() },
  })

  function onSaved(o: RetailOrder) {
    setForm(null)
    const msgs: { tone: 'success' | 'warning'; text: string }[] = [{
      tone: 'success',
      text: `Đã lưu đơn ${o.number} (${STATUS_LABEL[o.status]}). Doanh thu ${fmtVnd(o.amounts.revenue)}, giá vốn ${fmtVnd(o.amounts.cogs)}, lợi nhuận trước phân bổ ${fmtVnd(o.amounts.profit_before_allocation)} (số do máy chủ tính).${o.status === 'completed' ? '' : ' Đơn chưa Hoàn thành nên chưa tính vào P&L.'}`,
    }]
    if (o.date < from || o.date > to) msgs.push({ tone: 'warning', text: `Ngày bán ${fmtDate(o.date)} nằm ngoài kỳ đang chọn (${fmtDate(from)} – ${fmtDate(to)}), nên đơn ${o.number} không hiện trong danh sách và KPI của kỳ này. Đổi kỳ để xem đơn.` })
    setFlash(msgs)
    refresh()
  }

  const s = summary.data
  const list = orders.data ?? []

  const tabBtn = (id: Tab, label: string) => (
    <button
      role="tab" aria-selected={tab === id} id={`tab-${id}`} aria-controls={`panel-${id}`} onClick={() => setTab(id)}
      className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${tab === id ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}
    >{label}</button>
  )

  return (
    <>
      <PageHeader
        title="Bán lẻ"
        subtitle="Đơn bán trực tiếp. Chỉ đơn Hoàn thành mới được tính vào doanh thu và giá vốn của P&L."
        actions={<><Button onClick={() => setForm({ order: null })}><Plus className="h-4 w-4" />Tạo đơn</Button></>}
      />

      <div className="space-y-6">
        <Flash items={flash} />

        <section aria-label="Chỉ số bán lẻ trong kỳ">
          {summary.isLoading && <Spinner />}
          <ErrorBox error={summary.error} onRetry={() => summary.refetch()} />
          {s && (
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
              <Stat label="Doanh thu" value={fmtVnd(s.kpi.revenue)} sub="Đơn Hoàn thành, gồm phí ship thu khách" />
              <Stat label="Giá vốn" value={fmtVnd(s.kpi.cogs)} sub={s.kpi.revenue ? `${((s.kpi.cogs / s.kpi.revenue) * 100).toFixed(1).replace('.', ',')}% doanh thu` : undefined} />
              <Stat label="Chi trực tiếp khác" value={fmtVnd(s.kpi.direct_other)} sub="Ship thực tế + chi khác" />
              <Stat label="LN trước phân bổ" value={fmtVnd(s.kpi.profit_before_allocation)} tone={s.kpi.profit_before_allocation >= 0 ? 'good' : 'bad'} sub="Chưa trừ chi phí bổ sung" />
              <Stat
                label="Số đơn" value={fmtNum(s.kpi.orders)}
                sub={`Nháp ${s.counts.draft} · Hoàn thành ${s.counts.completed} · Hủy ${s.counts.cancelled}`}
              />
            </div>
          )}
          {s && s.warnings.length > 0 && <div className="mt-3 space-y-2">{s.warnings.map((w) => <Notice key={w} tone="info">{w}</Notice>)}</div>}
          {s && <p className="mt-2 text-xs text-ink-500">KPI theo kỳ {fmtDate(from)} – {fmtDate(to)}, không đổi theo ô tìm kiếm hay bộ lọc trạng thái.</p>}
        </section>

        <Card padded={false}>
          <div role="tablist" aria-label="Chế độ xem bán lẻ" className="flex overflow-x-auto border-b border-ink-100 px-2">
            {tabBtn('orders', 'Danh sách đơn')}{tabBtn('daily', 'Theo ngày')}{tabBtn('products', 'Theo mã sản phẩm')}
          </div>

          {tab === 'orders' && (
            <div role="tabpanel" id="panel-orders" aria-labelledby="tab-orders" className="p-4">
              <div className="mb-3 flex flex-wrap items-end gap-3">
                <label className="field block min-w-[12rem] flex-1">
                  <span>Tìm theo số đơn, tên khách, điện thoại</span>
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden />
                    <input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="VD: BL-2026 hoặc 0912…" />
                  </div>
                </label>
                <label className="field block w-44">
                  <span>Trạng thái</span>
                  <select value={status} onChange={(e) => setStatus(e.target.value as '' | OrderStatus)}>
                    <option value="">Tất cả</option><option value="draft">Nháp</option><option value="completed">Hoàn thành</option><option value="cancelled">Đã hủy</option>
                  </select>
                </label>
                <Button variant="secondary" disabled={!list.length} onClick={() => downloadText(`ban-le_${from}_${to}.csv`, ordersToCsv(list))}>
                  <Download className="h-4 w-4" />Xuất CSV
                </Button>
              </div>
              {orders.isLoading && <Spinner />}
              <ErrorBox error={orders.error} onRetry={() => orders.refetch()} />
              {orders.data && list.length === 0 && <Empty>{q || status ? 'Không có đơn nào khớp bộ lọc.' : 'Chưa có đơn bán lẻ trong kỳ này. Bấm "Tạo đơn" để thêm.'}</Empty>}
              {list.length > 0 && (
                <Table paginate unit="đơn" head={[{ label: 'Số đơn' }, { label: 'Ngày' }, { label: 'Khách hàng' }, { label: 'Trạng thái' }, { label: 'Doanh thu', right: true }, { label: 'Giá vốn', right: true }, { label: 'LN trước phân bổ', right: true }, { label: 'Còn phải trả', right: true }, { label: 'Thao tác', right: true }]}>
                  {list.map((o) => {
                    const a = o.amounts
                    const dim = o.status !== 'completed' ? 'text-ink-500' : ''
                    return (
                      <tr key={o.id}>
                        <Td className="whitespace-nowrap font-semibold"><span className="inline-flex items-center gap-1">{o.number}<CopyButton value={o.number} label="số đơn" /></span></Td>
                        <Td className="whitespace-nowrap">{fmtDate(o.date)}</Td>
                        <Td><div>{o.customer_name}</div>{o.phone && <div className="text-xs text-ink-500">{o.phone}</div>}</Td>
                        <Td><Badge tone={STATUS_TONE[o.status]}>{STATUS_LABEL[o.status]}</Badge></Td>
                        <Td right className={dim}>{fmtNum(a.revenue)}</Td>
                        <Td right className={dim}>{a.missing_cost ? <Badge tone="amber">Thiếu giá vốn</Badge> : fmtNum(a.cogs)}</Td>
                        <Td right className={o.status === 'completed' ? profitClass(a.profit_before_allocation) : dim}>{fmtNum(a.profit_before_allocation)}</Td>
                        <Td right className={dim}>{fmtNum(a.remaining)}</Td>
                        <Td right>
                          <ActionMenu label={`Thao tác với đơn ${o.number}`} actions={[
                            o.status !== 'cancelled' && { label: 'Sửa đơn', icon: Pencil, onSelect: () => setForm({ order: o }) },
                            o.status !== 'cancelled' && { label: 'Hủy đơn', icon: Ban, danger: true, onSelect: () => { cancel.reset(); setCancelTarget(o) } },
                            o.status === 'draft' && { label: 'Xóa đơn nháp', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setDeleteTarget(o) } },
                          ]} />
                        </Td>
                      </tr>
                    )
                  })}
                </Table>
              )}
              {orders.data && list.length >= 1000 && <p className="mt-2 text-xs text-ink-500">Chỉ hiển thị 1.000 đơn đầu tiên; hãy thu hẹp kỳ hoặc bộ lọc.</p>}
            </div>
          )}

          {tab === 'daily' && (
            <div role="tabpanel" id="panel-daily" aria-labelledby="tab-daily" className="p-4">
              <p className="mb-3 text-xs text-ink-500">Chỉ tính đơn Hoàn thành trong kỳ.</p>
              {summary.isLoading && <Spinner />}
              {s && s.daily.length === 0 && <Empty>Chưa có đơn Hoàn thành trong kỳ này.</Empty>}
              {s && s.daily.length > 0 && (
                <Table paginate unit="ngày" pageParam="p175" head={[{ label: 'Ngày' }, { label: 'Số đơn', right: true }, { label: 'Doanh thu', right: true }, { label: 'Giá vốn', right: true }, { label: 'Chi trực tiếp khác', right: true }, { label: 'LN trước phân bổ', right: true }, { label: 'Số áo', right: true }]}>
                  {s.daily.map((d) => (
                    <tr key={d.date}>
                      <Td className="whitespace-nowrap">{fmtDate(d.date)}</Td><Td right>{fmtNum(d.orders)}</Td><Td right>{fmtNum(d.revenue)}</Td><Td right>{fmtNum(d.cogs)}</Td>
                      <Td right>{fmtNum(d.direct_other)}</Td><Td right className={profitClass(d.profit_before_allocation)}>{fmtNum(d.profit_before_allocation)}</Td><Td right>{fmtNum(d.shirts)}</Td>
                    </tr>
                  ))}
                  <tr className="bg-ink-50 font-semibold">
                    <Td>Tổng</Td><Td right>{fmtNum(s.kpi.orders)}</Td><Td right>{fmtNum(s.kpi.revenue)}</Td><Td right>{fmtNum(s.kpi.cogs)}</Td>
                    <Td right>{fmtNum(s.kpi.direct_other)}</Td><Td right className={profitClass(s.kpi.profit_before_allocation)}>{fmtNum(s.kpi.profit_before_allocation)}</Td><Td right>{fmtNum(s.kpi.shirts)}</Td>
                  </tr>
                </Table>
              )}
            </div>
          )}

          {tab === 'products' && (
            <div role="tabpanel" id="panel-products" aria-labelledby="tab-products" className="p-4">
              <p className="mb-3 text-xs text-ink-500">Doanh thu sản phẩm đã phân bổ giảm giá toàn đơn theo tỷ trọng, chưa gồm phí vận chuyển thu khách nên tổng có thể nhỏ hơn doanh thu đơn.</p>
              {summary.isLoading && <Spinner />}
              {s && s.products.length === 0 && <Empty>Chưa có đơn Hoàn thành trong kỳ này.</Empty>}
              {s && s.products.length > 0 && (
                <Table paginate unit="mã" pageParam="p197" head={[{ label: 'Mã sản phẩm' }, { label: 'Số lượng', right: true }, { label: 'Doanh thu', right: true }, { label: 'Giá vốn', right: true }, { label: 'Lợi nhuận gộp', right: true }]}>
                  {s.products.map((p) => (
                    <tr key={p.product_code}>
                      <Td className="font-medium">{p.product_code}</Td><Td right>{fmtNum(p.quantity)}</Td><Td right>{fmtNum(p.revenue)}</Td><Td right>{fmtNum(p.cogs)}</Td>
                      <Td right className={profitClass(p.revenue - p.cogs)}>{fmtNum(p.revenue - p.cogs)}</Td>
                    </tr>
                  ))}
                </Table>
              )}
            </div>
          )}
        </Card>
      </div>

      {form && <RetailOrderForm order={form.order} periodFrom={from} periodTo={to} onClose={() => setForm(null)} onSaved={onSaved} />}

      <Modal
        open={!!cancelTarget} title={`Hủy đơn ${cancelTarget?.number ?? ''}`} onClose={() => setCancelTarget(null)}
        footer={<><Button variant="ghost" onClick={() => setCancelTarget(null)}>Không hủy</Button><Button variant="danger" loading={cancel.isPending} onClick={() => cancelTarget && cancel.mutate(cancelTarget)}>Xác nhận hủy đơn</Button></>}
      >
        <div className="space-y-3 text-sm">
          <p>Hủy đơn sẽ chuyển trạng thái sang <strong>Đã hủy</strong>: đơn không còn tính vào doanh thu, giá vốn và KPI.</p>
          <ul className="list-disc space-y-1 pl-5 text-ink-700">
            <li>Đơn vẫn được giữ lại để xem lịch sử và đối chiếu.</li>
            <li>Hệ thống <strong>không tự tạo hoàn tiền</strong>. Nếu đã nhận tiền của khách, hãy xử lý hoàn tiền riêng.</li>
            <li>Đơn đã hủy không thể sửa hay xóa.</li>
          </ul>
          <ErrorBox error={cancel.error} />
        </div>
      </Modal>

      <Modal
        open={!!deleteTarget} title={`Xóa đơn nháp ${deleteTarget?.number ?? ''}`} onClose={() => setDeleteTarget(null)}
        footer={<><Button variant="ghost" onClick={() => setDeleteTarget(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => deleteTarget && remove.mutate(deleteTarget)}>Xóa vĩnh viễn</Button></>}
      >
        <div className="space-y-3 text-sm">
          <p>Xóa đơn nháp <strong>{deleteTarget?.number}</strong> ({deleteTarget?.customer_name}) vĩnh viễn, không khôi phục được. Chỉ đơn Nháp mới được xóa; đơn Hoàn thành hãy dùng "Hủy đơn".</p>
          <ErrorBox error={remove.error} />
        </div>
      </Modal>
    </>
  )
}
