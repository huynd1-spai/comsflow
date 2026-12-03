// QC starts from what was received: every receiving slip with its lines and how far each line has been checked.
import { useMutation, useQuery } from '@tanstack/react-query'
import { ClipboardCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import type { Receipt } from './production-model'
import { useCapabilities, useRefresh } from './production-quality-parts'
import type { BatchDetail, Source } from './production-quality-model'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, Spinner, Table, Td } from './ui'

export const useReceipts = () => useQuery({ queryKey: ['production', 'receipts-for-qc'], queryFn: () => get<Receipt[]>('/production/receipts', { limit: 300 }) })

const sum = (xs: Source[], f: (s: Source) => number) => xs.reduce((n, s) => n + f(s), 0)
/** Units still waiting for their first check / accepted / sent for repair or re-check / rejected, over a set of QC sources. */
const tally = (xs: Source[]) => ({ qty: sum(xs, (s) => s.qty), waiting: sum(xs, (s) => (s.state === 'legacy' ? 0 : s.pending_first)), accepted: sum(xs, (s) => s.accepted), rework: sum(xs, (s) => s.rework_open + s.reqc), rejected: sum(xs, (s) => s.rejected) })

export function ReceiptsTab({ sources, supplier, onOpenReceipt }: { sources: Source[]; supplier: string; onOpenReceipt: (id: string) => void }) {
  const q = useReceipts()
  const rows = (q.data ?? []).filter((r) => !supplier || r.supplier === supplier)
  return (
    <Card padded={false} title="Phiếu nhận hàng" description="Mỗi phiếu là một lần nhận hàng sản xuất. Mở phiếu để xem từng dòng và kiểm theo mẫu chuẩn.">
      <ErrorBox error={q.error} />
      {q.isLoading && <Spinner />}
      {q.data && (!rows.length ? <div className="p-4"><Empty>Chưa có phiếu nhận hàng. Nhận hàng ở “Nhận đơn hàng sản xuất”, phiếu sẽ hiện ở đây để kiểm.</Empty></div> : (
        <Table paginate unit="phiếu" pageParam="rc" head={[{ label: 'Phiếu' }, { label: 'Lệnh · xưởng' }, { label: 'Nhận', right: true }, { label: 'Chờ kiểm', right: true }, { label: 'Đạt', right: true }, { label: 'Sửa', right: true }, { label: 'Loại', right: true }, { label: 'Tình trạng' }]}>
          {rows.map((r) => {
            const t = tally(sources.filter((s) => s.receipt_id === r.id))
            return (
              <tr key={r.id}>
                <Td><button type="button" className="whitespace-nowrap font-semibold text-brand-700 underline" onClick={() => onOpenReceipt(r.id)}>{r.number}</button><div className="text-xs text-ink-500">{fmtDate(r.date)}</div></Td>
                <Td>{r.order_code}<div className="text-xs text-ink-500">{r.supplier}</div></Td>
                <Td right>{fmtNum(r.total)}</Td><Td right>{fmtNum(t.waiting)}</Td><Td right>{fmtNum(t.accepted)}</Td><Td right>{fmtNum(t.rework)}</Td><Td right>{fmtNum(t.rejected)}</Td>
                <Td>{r.void ? <Badge tone="gray">Đã hủy phiếu</Badge> : t.waiting > 0 ? <Badge tone="brand">Còn {fmtNum(t.waiting)} chờ kiểm</Badge> : <Badge tone="green">Đã kiểm xong</Badge>}</Td>
              </tr>
            )
          })}
        </Table>
      ))}
    </Card>
  )
}

export function ReceiptDialog({ id, sources, onClose, onOpenLot }: { id: string; sources: Source[]; onClose: () => void; onOpenLot: (lotId: string) => void }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const q = useReceipts()
  const r = q.data?.find((x) => x.id === id)
  const mine = sources.filter((s) => s.receipt_id === id)
  const create = useMutation({ meta: { success: 'Đã tạo lô QC.' },
    mutationFn: (sourceId: string) => post<BatchDetail>('/production/qc-batches', { source_ids: [sourceId] }),
    onSuccess: (b) => { refresh(); onOpenLot(b.id) },
  })
  const t = tally(mine)
  return (
    <Modal open wide title={r ? `Phiếu nhận ${r.number}` : 'Phiếu nhận hàng'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} />
      {r && (
        <div className="space-y-3 text-sm">
          <p>Ngày nhận <b>{fmtDate(r.date)}</b> · lệnh <Link className="underline" to={`/production/orders?order=${r.order_id}`}>{r.order_code}</Link> · xưởng <b>{r.supplier}</b> · người nhận {r.actor}</p>
          {r.note && <p className="whitespace-pre-line text-ink-700">{r.note}</p>}
          {r.void && <Notice tone="warning">Phiếu đã hủy: {r.void.reason} ({r.void.by}).</Notice>}
          <div className="flex flex-wrap gap-2"><Badge tone="gray" icon={false}>Nhận {fmtNum(r.total)}</Badge><Badge tone="brand" icon={false}>Chờ kiểm {fmtNum(t.waiting)}</Badge><Badge tone="green">Đạt {fmtNum(t.accepted)}</Badge><Badge tone={t.rework ? 'amber' : 'gray'} icon={false}>Sửa {fmtNum(t.rework)}</Badge><Badge tone={t.rejected ? 'red' : 'gray'} icon={false}>Loại {fmtNum(t.rejected)}</Badge></div>
          <Table head={[{ label: 'Mã · màu · size' }, { label: 'Nhận', right: true }, { label: 'Mẫu chuẩn' }, { label: 'Chờ kiểm', right: true }, { label: 'Đạt', right: true }, { label: 'Sửa', right: true }, { label: 'Loại', right: true }, { label: '' }]}>
            {r.lines.map((l, i) => {
              const s = mine.find((x) => x.sku === l.sku && x.color === l.color && x.size === l.size)
              return (
                <tr key={i}>
                  <Td>{l.sku} · {l.color} · {l.size}</Td><Td right>{fmtNum(l.qty)}</Td>
                  <Td>{!s ? '—' : s.standard ? <Badge tone="green">{s.standard.label}</Badge> : <Badge tone="amber">Chưa có mẫu chuẩn</Badge>}</Td>
                  <Td right>{s ? fmtNum(s.state === 'legacy' ? 0 : s.pending_first) : '—'}</Td><Td right>{s ? fmtNum(s.accepted) : '—'}</Td><Td right>{s ? fmtNum(s.rework_open + s.reqc) : '—'}</Td><Td right>{s ? fmtNum(s.rejected) : '—'}</Td>
                  <Td right>{s?.id && s.state === 'pending' && can('qc_record') && !r.void
                    ? <Button size="sm" loading={create.isPending && create.variables === s.id} onClick={() => create.mutate(s.id!)}><ClipboardCheck className="h-3.5 w-3.5" />Kiểm dòng này</Button>
                    : s?.state === 'blocked' ? <span className="text-xs text-ink-500">Cần chốt mẫu trước</span> : null}</Td>
                </tr>
              )
            })}
          </Table>
          <ErrorBox error={create.error} />
        </div>
      )}
    </Modal>
  )
}
