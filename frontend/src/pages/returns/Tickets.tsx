// "Xử lý hậu mãi": refund tickets for customers (phiếu hoàn tiền), as in the team's V25 returns app.
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { Ban, Download, FileText, Hourglass, Plus, RefreshCw, Settings2, Wallet } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import { FlowHeader } from '../../components/returns-flow'
import { useReturnsAccess } from '../../components/returns-parts'
import { TicketConfigDialog } from '../../components/returns-tickets-config'
import { TicketEditor } from '../../components/returns-tickets-editor'
import { TicketFilters } from '../../components/returns-tickets-filters'
import { BASE, CANCELLED, FILTER_DEFAULTS, OPEN, PAID, downloadTicketsCsv, filterProblem, listQuery, type FilterState, type TicketList } from '../../components/returns-tickets-model'
import { TicketTable } from '../../components/returns-tickets-table'
import { Button, Card, Empty, ErrorBox, Notice, Pagination, Spinner, Stat, toast } from '../../components/ui'
import { get } from '../../lib/api'
import { fmtNum, fmtVnd } from '../../lib/format'
import { useListState, useUrlPage } from '../../lib/listState'

const PAGE = 20

export default function ReturnsTickets() {
  const { canWrite, canManage } = useReturnsAccess()
  const [filters, patch] = useListState<keyof FilterState>(FILTER_DEFAULTS)
  const change = useCallback((p: Partial<FilterState>) => patch(p), [patch])
  const key = JSON.stringify(filters)
  const filtered = key !== JSON.stringify(FILTER_DEFAULTS)
  const [page, setPage] = useUrlPage(key)
  const problem = filterProblem(filters)
  const query = useMemo(() => listQuery(filters), [filters])
  const [editor, setEditor] = useState<{ id: string | null } | null>(null)
  const [config, setConfig] = useState(false)

  const list = useQuery({ queryKey: ['returns', 'tickets', 'list', query, page], queryFn: () => get<TicketList>(`${BASE}/data`, { ...query, page, page_size: PAGE }), placeholderData: keepPreviousData, enabled: !problem })
  const csv = useMutation({ mutationFn: () => downloadTicketsCsv(query), onSuccess: () => toast.success('Đã tải tệp CSV.'), onError: (e) => toast.error((e as Error).message) })
  const d = list.data
  const k = d?.kpis
  const status = filters.status
  const pick = (v: string) => change({ status: status === v ? '' : v })
  const card = (v: string, node: React.ReactNode) => <div className={clsx('rounded-xl transition', status === v && 'ring-2 ring-brand-500')}>{node}</div>

  return (
    <>
      <FlowHeader steps={false} title="Xử lý hậu mãi" subtitle="Phiếu hoàn tiền cho khách: ghi nhận yêu cầu, xác minh, hoàn tiền và giữ lịch sử từng lần cập nhật."
        actions={<>
          <Button variant="secondary" onClick={() => setConfig(true)}><Settings2 className="h-4 w-4" aria-hidden />Lý do &amp; phân loại</Button>
          <Button variant="secondary" aria-label="Làm mới dữ liệu" loading={list.isFetching && !list.isLoading} onClick={() => void list.refetch()}><RefreshCw className="h-4 w-4" /></Button>
          {canWrite && <Button onClick={() => setEditor({ id: null })}><Plus className="h-4 w-4" aria-hidden />Tạo phiếu hậu mãi</Button>}
        </>} />
      <div className="space-y-6">
        {d?.personal_masked && <Notice tone="info">Thông tin khách hàng, ngân hàng và ghi chú được ẩn theo quyền của bạn; chỉ owner, admin và manager xem được.</Notice>}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {card('', <Stat label="Tất cả phiếu" value={k ? fmtNum(k.total) : '—'} icon={FileText} sub="Theo các bộ lọc đang chọn" onClick={() => change({ status: '' })} />)}
          {card(OPEN, <Stat label="Đang xử lý" value={k ? fmtNum(k.open) : '—'} icon={Hourglass} sub={k ? `${fmtVnd(k.open_amount)} đề nghị hoàn` : undefined} onClick={() => pick(OPEN)} />)}
          {card(PAID, <Stat label="Đã ghi nhận hoàn tiền" value={k ? fmtVnd(k.paid_amount) : '—'} icon={Wallet} tone="good" sub={k ? `${fmtNum(k.paid)} phiếu` : undefined} onClick={() => pick(PAID)} />)}
          {card(CANCELLED, <Stat label="Phiếu đã hủy" value={k ? fmtNum(k.cancelled) : '—'} icon={Ban} sub="Giữ lại để đối chiếu lịch sử" onClick={() => pick(CANCELLED)} />)}
        </div>
        <TicketFilters value={filters} onChange={change} options={d?.filters} masked={!!d?.personal_masked} />
        <Card padded={false} title={<>Danh sách phiếu hậu mãi <span className="ml-1 text-sm font-normal text-ink-500">{fmtNum(d?.total ?? 0)} phiếu</span></>}
          description={d?.personal_masked ? 'Thông tin cá nhân được ẩn.' : 'Số tài khoản được che trong bảng; mở phiếu để xem đầy đủ.'}
          actions={canManage ? <Button size="sm" variant="secondary" loading={csv.isPending} disabled={!d?.total} title="Xuất tất cả phiếu trong bộ lọc, gồm thông tin ngân hàng đầy đủ" onClick={() => csv.mutate()}><Download className="h-4 w-4" aria-hidden />Xuất CSV</Button> : undefined}>
          {list.isLoading && <div className="p-4"><Spinner /></div>}
          {list.error && <div className="p-4"><ErrorBox error={list.error} onRetry={() => void list.refetch()} /></div>}
          {d && !d.items.length && (
            <div className="p-4"><Empty title={filtered ? 'Không có phiếu khớp bộ lọc' : 'Chưa có phiếu hậu mãi'}
              action={filtered ? <Button variant="secondary" onClick={() => change(FILTER_DEFAULTS)}>Bỏ bộ lọc</Button> : canWrite ? <Button onClick={() => setEditor({ id: null })}>Tạo phiếu hậu mãi</Button> : undefined}>
              {filtered ? 'Thử đổi ngày, lý do hoặc phân loại.' : 'Tạo phiếu đầu tiên để ghi nhận yêu cầu của khách.'}</Empty></div>
          )}
          {d && d.items.length > 0 && (
            <>
              <TicketTable items={d.items} onOpen={(t) => setEditor({ id: t.id })} />
              <Pagination page={page} pageSize={PAGE} total={d.total} onPage={setPage} unit="phiếu" busy={list.isFetching} />
            </>
          )}
        </Card>
        {canManage && <p className="text-xs text-ink-500">CSV xuất toàn bộ kết quả đang lọc, gồm số tài khoản đầy đủ; mỗi lần xuất được ghi nhật ký. Phiếu hậu mãi được lưu riêng với dữ liệu hàng hoàn trong kho.</p>}
      </div>
      {editor && <TicketEditor ticketId={editor.id} onClose={() => setEditor(null)} onManageConfig={() => setConfig(true)} />}
      {config && <TicketConfigDialog onClose={() => setConfig(false)} />}
    </>
  )
}
