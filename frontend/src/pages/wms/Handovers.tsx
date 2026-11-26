import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Plus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { HandoverWorkspace } from '../../components/wms-handover'
import { CarrierSelect, HandoverStatusBadge, MutationError, OfficeOnly, ReadOnlyNotice, WarehouseSelect, useWmsAccess } from '../../components/wms-ui'
import { HANDOVER_NAME, fmtDateTime, type Handover } from '../../components/wms-model'
import { post, get } from '../../lib/api'
import { fmtNum } from '../../lib/format'

const PAGE = 50

export default function WmsHandovers() {
  return <OfficeOnly><HandoversPage /></OfficeOnly>
}

function HandoversPage() {
  const qc = useQueryClient()
  const { canManage: canWrite } = useWmsAccess()
  const [params, setParams] = useSearchParams()
  const id = params.get('id')
  const [status, setStatus] = useState('')
  const [carrier, setCarrier] = useState('')
  const [offset, setOffset] = useState(0)
  const [creating, setCreating] = useState(false)

  const list = useQuery({
    queryKey: ['wms', 'handovers', status, carrier, offset],
    queryFn: () => get<{ total: number; items: Handover[] }>('/wms/handovers', { status: status || undefined, carrier_id: carrier || undefined, limit: PAGE, offset }),
    placeholderData: keepPreviousData,
    enabled: !id,
  })
  const openHandover = (hid: string) => setParams({ id: hid })
  const backToList = () => { setParams({}); void qc.invalidateQueries({ queryKey: ['wms', 'handovers'] }) }

  if (id) {
    return (
      <>
        <PageHeader title="Bàn giao vận chuyển" subtitle="Quét các kiện đã xuất kho vào phiếu, đếm cùng nhân viên vận chuyển rồi xác nhận." />
        <HandoverWorkspace id={id} onBack={backToList} />
      </>
    )
  }

  const total = list.data?.total ?? 0
  return (
    <>
      <PageHeader
        title="Bàn giao vận chuyển"
        subtitle="Mỗi phiếu gom các kiện đã quét xuất kho của một đơn vị vận chuyển. Xác nhận phiếu khi nhân viên vận chuyển đã nhận hàng."
        actions={canWrite ? <Button onClick={() => setCreating(true)}><Plus className="h-4 w-4" />Tạo phiếu bàn giao</Button> : undefined}
      />
      {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
      <div className="space-y-4">
        <Card>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Trạng thái" className="w-full sm:w-48">
              <select value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0) }}>
                <option value="">Tất cả</option>
                {Object.entries(HANDOVER_NAME).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Field>
            <CarrierSelect className="w-full sm:w-56" value={carrier} onChange={(v) => { setCarrier(v); setOffset(0) }} />
          </div>
        </Card>
        <Card padded={false}>
          <div className="p-4">
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {list.data && list.data.items.length === 0 && <Empty>Chưa có phiếu bàn giao nào{status || carrier ? ' khớp bộ lọc' : ''}. {canWrite ? 'Bấm "Tạo phiếu bàn giao" để bắt đầu.' : ''}</Empty>}
            {list.data && list.data.items.length > 0 && (
              <div className={list.isPlaceholderData ? 'opacity-60' : ''}>
                <Table head={[{ label: 'Số phiếu' }, { label: 'ĐVVC' }, { label: 'Kho' }, { label: 'Trạng thái' }, { label: 'Đã quét', right: true }, { label: 'VC nhận', right: true }, { label: 'Chênh lệch', right: true }, { label: 'Tạo lúc' }, { label: 'Xác nhận lúc' }]}>
                  {list.data.items.map((h) => (
                    <tr key={h.id} className="cursor-pointer hover:bg-ink-50" onClick={() => openHandover(h.id)}>
                      <Td className="whitespace-nowrap font-medium">
                        <button type="button" className="text-brand-700 hover:underline" onClick={(e) => { e.stopPropagation(); openHandover(h.id) }}>{h.number}</button>
                      </Td>
                      <Td>{h.carrier_name}</Td>
                      <Td>{h.warehouse_name || '—'}</Td>
                      <Td><HandoverStatusBadge status={h.status} /></Td>
                      <Td right>{fmtNum(h.expected_count)}</Td>
                      <Td right>{h.carrier_count == null ? '—' : fmtNum(h.carrier_count)}</Td>
                      <Td right className={h.discrepancy ? 'font-semibold text-rose-600' : ''}>{h.discrepancy == null ? '—' : `${h.discrepancy > 0 ? '+' : ''}${fmtNum(h.discrepancy)}`}</Td>
                      <Td className="num whitespace-nowrap">{fmtDateTime(h.created_at)}</Td>
                      <Td className="num whitespace-nowrap">{fmtDateTime(h.confirmed_at)}</Td>
                    </tr>
                  ))}
                </Table>
              </div>
            )}
          </div>
          {total > PAGE && (
            <nav aria-label="Phân trang" className="flex items-center justify-between gap-2 border-t border-ink-100 px-4 py-3 text-sm">
              <span className="num text-ink-500">{fmtNum(offset + 1)}–{fmtNum(Math.min(offset + PAGE, total))} / {fmtNum(total)} phiếu</span>
              <div className="flex gap-2">
                <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}><ChevronLeft className="h-4 w-4" />Trước</Button>
                <Button size="sm" variant="secondary" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Sau<ChevronRight className="h-4 w-4" /></Button>
              </div>
            </nav>
          )}
        </Card>
      </div>
      {creating && <CreateModal onClose={() => setCreating(false)} onCreated={(h) => { setCreating(false); openHandover(h.id) }} />}
    </>
  )
}

function CreateModal({ onClose, onCreated }: { onClose: () => void; onCreated: (h: Handover) => void }) {
  const qc = useQueryClient()
  const [carrier, setCarrier] = useState('')
  const [warehouse, setWarehouse] = useState('')
  const [note, setNote] = useState('')
  const save = useMutation({
    mutationFn: () => post<Handover>('/wms/handovers', { carrier_id: carrier, warehouse_id: warehouse ? Number(warehouse) : null, note }),
    onSuccess: (h) => { void qc.invalidateQueries({ queryKey: ['wms', 'handovers'] }); onCreated(h) },
  })
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate() }
  return (
    <Modal open title="Tạo phiếu bàn giao" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button type="submit" form="wms-handover-form" loading={save.isPending} disabled={!carrier}>Tạo và bắt đầu quét</Button></>}>
      <form id="wms-handover-form" onSubmit={submit} className="space-y-3">
        <CarrierSelect value={carrier} onChange={setCarrier} label="Đơn vị vận chuyển *" emptyLabel="— Chọn đơn vị vận chuyển —" />
        <WarehouseSelect value={warehouse} onChange={setWarehouse} emptyLabel="— Không ràng buộc kho —" />
        <Field label="Ghi chú"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <p className="text-xs text-ink-500">Chỉ thêm được kiện đã quét xuất kho, chưa nằm trong phiếu khác và cùng đơn vị vận chuyển. Danh sách ĐVVC lấy từ Master Data (đối tác loại DVVC).</p>
        <MutationError error={save.error} />
      </form>
    </Modal>
  )
}
