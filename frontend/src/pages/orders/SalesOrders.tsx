import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, CheckCheck, CheckCircle2, Eye, FileEdit, Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { OrderDetailModal } from '../../components/orders-detail'
import {
  SALES_EDITABLE, SALES_TRANSITIONS, STATUS_NAME,
  type SalesOrder, type SalesStatus, type SalesType, type UnifiedOrder,
} from '../../components/orders-model'
import { OrderStatusBadge } from '../../components/orders-parts'
import { SalesOrderForm, useWarehouses } from '../../components/orders-sales-form'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { usePeriod } from '../../context/PeriodContext'
import { ApiError, del, get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

type FormTarget = { order: SalesOrder | null } | null
type Flash = { tone: 'success' | 'warning'; text: string }

const STATUS_FILTERS: SalesStatus[] = ['draft', 'confirmed', 'completed', 'cancelled']

const TARGET_COPY: Record<SalesStatus, { title: string; button: string; variant: 'primary' | 'danger' | 'secondary'; body: string[] }> = {
  confirmed: {
    title: 'Xác nhận đơn', button: 'Xác nhận đơn', variant: 'primary',
    body: ['Đơn chuyển từ Nháp sang Đã xác nhận: nghĩa là đã chốt nội dung với khách / người nhận.', 'Đơn Đã xác nhận vẫn sửa được và có thể đưa về Nháp.'],
  },
  completed: {
    title: 'Hoàn thành đơn', button: 'Hoàn thành đơn', variant: 'primary',
    body: ['Chỉ hoàn thành được khi mọi dòng sản phẩm đã có giá vốn. Nếu còn dòng thiếu giá vốn, hệ thống sẽ từ chối; hãy kiểm tra từng dòng, sửa đơn (bổ sung bảng giá hoặc nhập giá vốn tay có ghi nguồn) rồi thử lại.', 'Đơn Hoàn thành không sửa được nữa; nếu cần làm lại, hãy Hủy đơn và tạo đơn mới.'],
  },
  draft: {
    title: 'Đưa đơn về Nháp', button: 'Về Nháp', variant: 'secondary',
    body: ['Đơn quay lại trạng thái Nháp để chỉnh sửa tự do, và có thể xóa nếu không dùng nữa.'],
  },
  cancelled: {
    title: 'Hủy đơn', button: 'Xác nhận hủy đơn', variant: 'danger',
    body: ['Đơn chuyển sang Đã hủy và không còn tính vào doanh thu.', 'Lịch sử đơn vẫn được giữ lại để đối chiếu; đơn đã hủy không thể sửa, xóa hay mở lại.', 'Hệ thống không tự tạo hoàn tiền: nếu đã nhận tiền, hãy xử lý hoàn tiền riêng.'],
  },
}

const ACTION_META: Record<SalesStatus, { label: string; icon: typeof Ban }> = {
  confirmed: { label: 'Xác nhận', icon: CheckCircle2 },
  completed: { label: 'Hoàn thành', icon: CheckCheck },
  draft: { label: 'Về nháp', icon: FileEdit },
  cancelled: { label: 'Hủy', icon: Ban },
}

const toUnified = (o: SalesOrder): UnifiedOrder => ({
  channel: o.order_type, ref: o.id, number: o.number, date: o.date, customer: o.customer_name || o.partner_name || '',
  qty: o.lines.reduce((a, l) => a + l.quantity, 0), revenue: o.amounts.revenue, settle: null, status: o.status,
  status_label: STATUS_NAME[o.status] ?? o.status, status_text: STATUS_NAME[o.status] ?? o.status, codes: o.lines.map((l) => l.product_code), source: 'native',
})

export default function SalesOrders() {
  const { from, to } = usePeriod()
  const { workspace } = useAuth()
  const qc = useQueryClient()
  const canWrite = !!workspace?.can.orders_write
  const [type, setType] = useState<SalesType>('wholesale')
  const [status, setStatus] = useState<'' | SalesStatus>('')
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  const [form, setForm] = useState<FormTarget>(null)
  const [statusTarget, setStatusTarget] = useState<{ order: SalesOrder; to: SalesStatus } | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<SalesOrder | null>(null)
  const [viewing, setViewing] = useState<SalesOrder | null>(null)
  const [flash, setFlash] = useState<Flash[]>([])

  useEffect(() => {
    const t = window.setTimeout(() => setQ(search.trim()), 300)
    return () => window.clearTimeout(t)
  }, [search])

  const warehouses = useWarehouses()
  const whName = new Map((warehouses.data ?? []).map((w) => [w.id, w.name]))

  const list = useQuery({
    queryKey: ['orders', 'sales', type, status, q, from, to],
    queryFn: () => get<SalesOrder[]>('/orders/sales', { order_type: type, status: status || undefined, q: q || undefined, date_from: from, date_to: to }),
  })
  const rows = list.data ?? []

  const refresh = () => { void qc.invalidateQueries({ queryKey: ['orders'] }) } // covers ['orders','summary'], list and detail

  const changeStatus = useMutation({
    mutationFn: ({ order, to: target }: { order: SalesOrder; to: SalesStatus }) => post<SalesOrder>(`/orders/sales/${order.id}/status`, { status: target, version: order.version }),
    onSuccess: (o) => {
      setStatusTarget(null)
      setFlash([{ tone: 'success', text: `Đơn ${o.number} đã chuyển sang "${STATUS_NAME[o.status]}".` }])
      refresh()
    },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })
  const remove = useMutation({
    mutationFn: (o: SalesOrder) => del(`/orders/sales/${o.id}`),
    onSuccess: (_r, o) => { setDeleteTarget(null); setFlash([{ tone: 'success', text: `Đã xóa đơn nháp ${o.number}.` }]); refresh() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })

  function onSaved(o: SalesOrder, created: boolean) {
    const a = o.amounts
    const msgs: Flash[] = [{
      tone: 'success',
      text: `Đã ${created ? 'tạo' : 'lưu'} đơn ${o.number} (${STATUS_NAME[o.status]}). Doanh thu ${fmtVnd(a.revenue)}, giá vốn ${a.missing_cost ? 'còn dòng thiếu' : fmtVnd(a.cogs)} (số do máy chủ tính).`,
    }]
    if (o.date < from || o.date > to) msgs.push({ tone: 'warning', text: `Ngày đơn ${fmtDate(o.date)} nằm ngoài kỳ đang chọn (${fmtDate(from)} – ${fmtDate(to)}), nên đơn ${o.number} không hiện trong danh sách của kỳ này. Đổi kỳ để xem đơn.` })
    setFlash(msgs)
    refresh()
  }

  const tabBtn = (id: SalesType, label: string) => (
    <button
      role="tab" aria-selected={type === id} id={`tab-${id}`} aria-controls="panel-sales"
      onClick={() => { setType(id); setStatus(''); setSearch(''); setQ('') }}
      className={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${type === id ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}
    >{label}</button>
  )

  const internal = type === 'internal'
  const heads = [
    { label: 'Số đơn' }, { label: 'Ngày' }, { label: internal ? 'Người nhận / đối tác' : 'Khách hàng / đối tác' },
    ...(internal ? [{ label: 'Mục đích' }] : []),
    { label: 'Kho' }, { label: 'Doanh thu', right: true }, { label: 'Giá vốn', right: true }, { label: 'Trạng thái' }, { label: 'Thao tác', right: true },
  ]

  return (
    <>
      <PageHeader
        title="Đơn sỉ & nội bộ"
        subtitle="Đơn bán sỉ cho khách và đơn nội bộ (gửi mẫu, gửi KOC, quà tặng, dùng nội bộ). Mới tạo luôn là Nháp."
        actions={canWrite ? <Button onClick={() => setForm({ order: null })}><Plus className="h-4 w-4" />{internal ? 'Tạo đơn nội bộ' : 'Tạo đơn sỉ'}</Button> : undefined}
      />

      <div className="space-y-4">
        <Notice tone="warning">Đơn sỉ và đơn nội bộ chưa được tính vào P&amp;L Tài chính trong phiên bản này.</Notice>
        {!canWrite && <Notice tone="info">Bạn chỉ có quyền xem: không tạo, sửa hay đổi trạng thái đơn được.</Notice>}
        {flash.map((f, i) => <Notice key={i} tone={f.tone}>{f.text}</Notice>)}

        <Card padded={false}>
          <div role="tablist" aria-label="Loại đơn" className="flex overflow-x-auto border-b border-ink-100 px-2">
            {tabBtn('wholesale', 'Đơn sỉ')}{tabBtn('internal', 'Đơn nội bộ')}
          </div>

          <div role="tabpanel" id="panel-sales" aria-labelledby={`tab-${type}`} className="p-4">
            <div className="mb-3 flex flex-wrap items-end gap-3">
              <label className="field block min-w-[12rem] flex-1">
                <span>{internal ? 'Tìm theo số đơn, người nhận, mục đích' : 'Tìm theo số đơn, tên khách'}</span>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden />
                  <input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={internal ? 'VD: NB-2026 hoặc Gửi KOC' : 'VD: SI-2026 hoặc tên khách'} />
                </div>
              </label>
              <label className="field block w-full sm:w-48">
                <span>Trạng thái</span>
                <select value={status} onChange={(e) => setStatus(e.target.value as '' | SalesStatus)}>
                  <option value="">Tất cả</option>
                  {STATUS_FILTERS.map((s) => <option key={s} value={s}>{STATUS_NAME[s]}</option>)}
                </select>
              </label>
            </div>
            <p className="mb-3 text-xs text-ink-500">Danh sách theo kỳ {fmtDate(from)} – {fmtDate(to)} (đổi kỳ ở thanh trên cùng).</p>

            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {list.data && rows.length === 0 && (
              <Empty>
                {q || status
                  ? 'Không có đơn nào khớp bộ lọc.'
                  : `Chưa có ${internal ? 'đơn nội bộ' : 'đơn sỉ'} trong kỳ này.${canWrite ? ' Bấm nút Tạo đơn để thêm.' : ''}`}
              </Empty>
            )}
            {rows.length > 0 && (
              <Table head={heads}>
                {rows.map((o) => {
                  const a = o.amounts
                  const dim = o.status === 'cancelled' || o.status === 'draft' ? 'text-ink-500' : ''
                  const who = o.partner_name || o.customer_name
                  const nexts = SALES_TRANSITIONS[o.status]
                  return (
                    <tr key={o.id}>
                      <Td className="whitespace-nowrap font-medium">{o.number}</Td>
                      <Td className="whitespace-nowrap">{fmtDate(o.date)}</Td>
                      <Td>
                        <div>{who || '—'}</div>
                        {o.partner_name && o.customer_name && o.customer_name !== o.partner_name && <div className="text-xs text-ink-500">{o.customer_name}</div>}
                      </Td>
                      {internal && <Td>{o.purpose || '—'}</Td>}
                      <Td className="whitespace-nowrap">{o.warehouse_id == null ? '—' : whName.get(o.warehouse_id) ?? `Kho #${o.warehouse_id}`}</Td>
                      <Td right className={dim}>{fmtNum(a.revenue)}</Td>
                      <Td right className={`whitespace-nowrap ${dim}`}>{a.missing_cost ? <Badge tone="amber">Thiếu giá vốn</Badge> : fmtNum(a.cogs)}</Td>
                      <Td><OrderStatusBadge status={o.status} /></Td>
                      <Td right>
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" aria-label={`Xem đơn ${o.number}`} onClick={() => setViewing(o)}><Eye className="h-4 w-4" /><span className="hidden xl:inline">Xem</span></Button>
                          {canWrite && SALES_EDITABLE.includes(o.status) && (
                            <Button size="sm" variant="ghost" aria-label={`Sửa đơn ${o.number}`} onClick={() => setForm({ order: o })}><Pencil className="h-4 w-4" /><span className="hidden xl:inline">Sửa</span></Button>
                          )}
                          {canWrite && nexts.map((t) => {
                            const { label, icon: Icon } = ACTION_META[t]
                            return (
                              <Button key={t} size="sm" variant="ghost" aria-label={`${label} đơn ${o.number}`} onClick={() => { changeStatus.reset(); setStatusTarget({ order: o, to: t }) }}>
                                <Icon className={`h-4 w-4 ${t === 'cancelled' ? 'text-rose-600' : ''}`} /><span className="hidden xl:inline">{label}</span>
                              </Button>
                            )
                          })}
                          {canWrite && o.status === 'draft' && (
                            <Button size="sm" variant="ghost" aria-label={`Xóa đơn nháp ${o.number}`} onClick={() => { remove.reset(); setDeleteTarget(o) }}><Trash2 className="h-4 w-4 text-rose-600" /><span className="hidden xl:inline">Xóa</span></Button>
                          )}
                        </div>
                      </Td>
                    </tr>
                  )
                })}
              </Table>
            )}
            {rows.length >= 500 && <p className="mt-2 text-xs text-ink-500">Chỉ hiển thị 500 đơn mới nhất; hãy thu hẹp kỳ hoặc bộ lọc.</p>}
          </div>
        </Card>
      </div>

      {form && canWrite && (
        <SalesOrderForm key={form.order?.id ?? 'new'} order={form.order} type={type} periodFrom={from} periodTo={to} onClose={() => setForm(null)} onSaved={onSaved} />
      )}
      {viewing && <OrderDetailModal order={toUnified(viewing)} onClose={() => setViewing(null)} />}

      {statusTarget && (
        <Modal
          open title={`${TARGET_COPY[statusTarget.to].title} ${statusTarget.order.number}`} onClose={() => setStatusTarget(null)}
          footer={(
            <>
              <Button variant="ghost" onClick={() => setStatusTarget(null)}>Đóng</Button>
              <Button variant={TARGET_COPY[statusTarget.to].variant} loading={changeStatus.isPending} onClick={() => changeStatus.mutate(statusTarget)}>{TARGET_COPY[statusTarget.to].button}</Button>
            </>
          )}
        >
          <div className="space-y-3 text-sm">
            <p>Đơn <strong>{statusTarget.order.number}</strong>: <OrderStatusBadge status={statusTarget.order.status} /> → <OrderStatusBadge status={statusTarget.to} /></p>
            <ul className="list-disc space-y-1 pl-5 text-ink-700">{TARGET_COPY[statusTarget.to].body.map((t) => <li key={t}>{t}</li>)}</ul>
            {statusTarget.to === 'completed' && statusTarget.order.amounts.missing_cost && (
              <Notice tone="warning">Đơn này đang còn dòng thiếu giá vốn, nên có thể bị từ chối. Hãy sửa đơn trước.</Notice>
            )}
            <ErrorBox error={changeStatus.error} />
            {changeStatus.error instanceof ApiError && changeStatus.error.status === 409 && (
              <p className="text-ink-700">Danh sách đã được tải lại; hãy đóng hộp thoại và kiểm tra trạng thái mới nhất của đơn.</p>
            )}
          </div>
        </Modal>
      )}

      {deleteTarget && (
        <Modal
          open title={`Xóa đơn nháp ${deleteTarget.number}`} onClose={() => setDeleteTarget(null)}
          footer={<><Button variant="ghost" onClick={() => setDeleteTarget(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate(deleteTarget)}>Xóa vĩnh viễn</Button></>}
        >
          <div className="space-y-3 text-sm">
            <p>Xóa đơn nháp <strong>{deleteTarget.number}</strong> vĩnh viễn, không khôi phục được. Chỉ đơn Nháp mới được xóa; đơn khác hãy dùng "Hủy" để giữ lịch sử.</p>
            <ErrorBox error={remove.error} />
          </div>
        </Modal>
      )}
    </>
  )
}
