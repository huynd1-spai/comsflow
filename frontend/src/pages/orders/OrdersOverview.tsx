import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PackagePlus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Stat, Table, Td, Copyable } from '../../components/ui'
import { OrderChannelBadge, OrderStatusBadge, channelName } from '../../components/orders-parts'
import { STATUS_ORDER, type OrdersChannelSummary, type OrdersSummary } from '../../components/orders-model'
import { useAuth } from '../../context/AuthContext'
import { usePeriod } from '../../context/PeriodContext'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd, fmtStamp } from '../../lib/format'
import { SERIES } from '../../lib/chart'

const fmtDateTime = fmtStamp

export default function OrdersOverview() {
  const { from, to } = usePeriod()
  const { workspace } = useAuth()
  const qc = useQueryClient()
  const canFinance = !!workspace?.can.finance
  const canMaster = !!workspace?.can.master_write

  const q = useQuery({ queryKey: ['orders', 'summary', from, to], queryFn: () => get<OrdersSummary>('/orders/summary', { date_from: from, date_to: to }) })
  const s = q.data

  const createProducts = useMutation({
    mutationFn: (codes: string[]) => post<{ created: string[] }>('/master/products/from-codes', { codes }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['orders'] })
      void qc.invalidateQueries({ queryKey: ['master'] })
    },
  })

  const chart = s?.channels.map((c) => ({ name: channelName(c.channel), revenue: Math.round(c.revenue) })) ?? []
  const hasRevenue = chart.some((c) => c.revenue > 0)

  return (
    <>
      <PageHeader
        title="Đồng bộ & tổng quan đơn hàng"
        subtitle={`Tổng hợp đơn các kênh trong kỳ ${fmtDate(from)} – ${fmtDate(to)}. Đổi kỳ ở thanh trên cùng.`}
        actions={<Link to="/orders/list" className="inline-flex items-center rounded-lg border border-ink-100 bg-white px-3.5 py-2 text-sm font-medium text-ink-800 hover:bg-ink-50">Xem danh sách đơn</Link>}
      />

      <div className="space-y-6">
        <Notice tone="info">
          <strong>Chưa có kết nối API trực tiếp với TikTok Shop hay Shopee.</strong> Đơn của hai sàn được đồng bộ từ các file xuất đơn/quyết toán đã nhập ở{' '}
          {canFinance ? <Link to="/finance/imports" className="font-medium underline">Tài chính &gt; Trung tâm dữ liệu</Link> : <span className="font-medium">Tài chính &gt; Trung tâm dữ liệu</span>}.
          Muốn thấy đơn mới, hãy nhập file mới. Đơn bán lẻ, đơn sỉ và đơn nội bộ được nhập trực tiếp trong ERP.
        </Notice>

        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />

        {s && (
          <>
            <section aria-label="Chỉ số tổng hợp" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Stat label="Tổng số đơn" info="Số đơn có ngày nằm trong kỳ, gồm mọi trạng thái của cả 5 kênh." value={fmtNum(s.total_orders)} sub="Mọi trạng thái, 5 kênh" />
              <Stat label="Tổng doanh thu" info="Doanh thu các đơn trong kỳ, đơn vị đồng. Không gồm đơn Nháp, Đã hủy, Hoàn/trả." value={fmtVnd(s.total_revenue)} sub="Không gồm Nháp, Đã hủy, Hoàn/trả" />
              <Stat label="Kênh có đơn" info="Số kênh bán có ít nhất một đơn trong kỳ." value={`${s.channels.filter((c) => c.orders > 0).length}/${s.channels.length}`} sub="Trong kỳ đang chọn" />
              <Stat
                label="Mã chưa có Master Data" value={fmtNum(s.unmapped_codes.length)}
                tone={s.unmapped_codes.length ? 'bad' : 'good'} sub={s.unmapped_codes.length ? 'Cần bổ sung để tra giá vốn' : 'Mọi mã đã được khai báo'}
              />
            </section>

            {s.notes.length > 0 && (
              <div className="space-y-2" aria-label="Lưu ý về số liệu">
                {s.notes.map((n) => <Notice key={n} tone="info">{n}</Notice>)}
              </div>
            )}

            <Card title="Doanh thu theo kênh (VND)">
              {hasRevenue ? (
                <div className="h-56" role="img" aria-label={`Biểu đồ doanh thu theo kênh: ${s.channels.map((c) => `${channelName(c.channel)} ${fmtVnd(c.revenue)}`).join('; ')}`}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chart}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                      <YAxis width={48} tickFormatter={(v) => `${Math.round(Number(v) / 1_000_000)}tr`} />
                      <Tooltip formatter={(v) => fmtVnd(Number(v))} />
                      <Bar dataKey="revenue" name="Doanh thu" fill={SERIES[0]} radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : <Empty>Chưa có doanh thu trong kỳ này.</Empty>}
            </Card>

            <section aria-label="Từng kênh" className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {s.channels.map((c) => <ChannelCard key={c.channel} c={c} canFinance={canFinance} />)}
            </section>

            <Card title="Chưa có trong Master Data" actions={s.unmapped_codes.length > 0 && <Link to="/master/products" className="text-sm font-medium text-brand-600 underline">Mở Sản phẩm</Link>}>
              {s.unmapped_codes.length === 0 ? (
                <p className="text-sm text-ink-500">Mọi mã sản phẩm trong đơn TikTok/Shopee của kỳ này đều đã có trong Master Data.</p>
              ) : (
                <div className="space-y-3">
                  <p className="text-sm text-ink-700">
                    Các mã dưới đây xuất hiện trong đơn đã nhập nhưng chưa được khai báo sản phẩm. Hãy tạo sản phẩm để quản lý giá vốn và tồn kho nhất quán.
                  </p>
                  <Table head={[{ label: 'Mã sản phẩm' }, { label: 'Số đơn', right: true }, { label: 'Kênh' }]}>
                    {s.unmapped_codes.map((u) => (
                      <tr key={u.code}>
                        <Td className="font-medium"><Copyable value={u.code} label="mã sản phẩm">{u.code}</Copyable></Td>
                        <Td right>{fmtNum(u.orders)}</Td>
                        <Td><div className="flex flex-wrap gap-1">{u.channels.map((ch) => <OrderChannelBadge key={ch} channel={ch} />)}</div></Td>
                      </tr>
                    ))}
                  </Table>
                  {canMaster ? (
                    <div className="flex flex-wrap items-center gap-3">
                      <Button loading={createProducts.isPending} onClick={() => createProducts.mutate(s.unmapped_codes.map((u) => u.code))}>
                        <PackagePlus className="h-4 w-4" />Tạo {s.unmapped_codes.length} sản phẩm từ các mã này
                      </Button>
                      <span className="text-xs text-ink-500">Chỉ tạo bản ghi tối thiểu (tên = mã); bạn bổ sung tên, danh mục sau trong Master Data.</span>
                    </div>
                  ) : <Notice tone="info">Bạn chỉ có quyền xem, nên không tạo sản phẩm từ trang này được.</Notice>}
                  <ErrorBox error={createProducts.error} />
                  {createProducts.data && (
                    <Notice tone="success">
                      {createProducts.data.created.length > 0
                        ? `Đã tạo ${createProducts.data.created.length} sản phẩm: ${createProducts.data.created.slice(0, 12).join(', ')}${createProducts.data.created.length > 12 ? '…' : ''}.`
                        : 'Không có mã nào cần tạo (có thể đã được khai báo hoặc mã không hợp lệ).'}
                    </Notice>
                  )}
                </div>
              )}
            </Card>
          </>
        )}
      </div>
    </>
  )
}

function ChannelCard({ c, canFinance }: { c: OrdersChannelSummary; canFinance: boolean }) {
  const statuses = STATUS_ORDER.filter((st) => (c.by_status[st] ?? 0) > 0)
  const extra = Object.keys(c.by_status).filter((st) => !STATUS_ORDER.includes(st as never) && c.by_status[st] > 0)
  return (
    <Card
      title={channelName(c.channel)}
      actions={c.orders > 0 && <Link to={`/orders/list?channel=${c.channel}`} className="text-xs font-medium text-brand-600 underline">Xem đơn</Link>}
    >
      <dl className="grid grid-cols-3 gap-2 text-sm">
        <div><dt className="text-xs text-ink-500">Đơn</dt><dd className="num text-lg font-semibold">{fmtNum(c.orders)}</dd></div>
        <div><dt className="text-xs text-ink-500">Số lượng</dt><dd className="num text-lg font-semibold">{fmtNum(c.qty)}</dd></div>
        <div className="col-span-3 sm:col-span-1"><dt className="text-xs text-ink-500">Doanh thu</dt><dd className="num text-lg font-semibold">{fmtVnd(c.revenue)}</dd></div>
      </dl>

      <div className="mt-3">
        <div className="mb-1 text-xs font-medium text-ink-500">Theo trạng thái</div>
        {statuses.length === 0 && extra.length === 0
          ? <span className="text-sm text-ink-500">Chưa có đơn trong kỳ.</span>
          : (
            <ul className="flex flex-wrap gap-x-3 gap-y-1.5">
              {statuses.map((st) => <li key={st} className="inline-flex items-center gap-1.5"><OrderStatusBadge status={st} /><span className="num text-sm font-medium">{fmtNum(c.by_status[st])}</span></li>)}
              {extra.map((st) => <li key={st} className="inline-flex items-center gap-1.5"><OrderStatusBadge status={st} /><span className="num text-sm font-medium">{fmtNum(c.by_status[st])}</span></li>)}
            </ul>
          )}
      </div>

      <p className="mt-3 text-xs text-ink-500">
        Đơn đầu tiên: {fmtDate(c.first_date)} · Đơn gần nhất: {fmtDate(c.last_date)}
      </p>

      <div className="mt-3 rounded-lg bg-ink-50 p-3 text-sm">
        <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Đồng bộ</div>
        {c.synced_by === 'import' ? (
          <div className="space-y-1">
            <Badge tone="blue">Đồng bộ qua file nhập</Badge>
            {c.last_import_at
              ? <p className="text-ink-700">Lần nhập gần nhất: <span className="num font-medium">{fmtDateTime(c.last_import_at)}</span></p>
              : (
                <p className="text-ink-700">
                  Chưa nhập file nào.{' '}
                  {canFinance && <Link to="/finance/imports" className="font-medium text-brand-600 underline">Nhập file ngay</Link>}
                </p>
              )}
          </div>
        ) : <Badge tone="green">Nhập trực tiếp trong ERP</Badge>}
      </div>
    </Card>
  )
}
