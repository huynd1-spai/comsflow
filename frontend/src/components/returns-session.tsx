/** Carrier hand-over session at the receiving desk: groups the parcels one courier brought, with photos / signed notes. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { get, post } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Badge, Button, Card, ErrorBox, Field, Table, Td } from './ui'
import { EvidenceList } from './returns-evidence'
import { useReturnCarriers } from './returns-parts'
import { MATCH_NAME, fmtDateTime, type HandoverSession } from './returns-model'

export function SessionPanel({ warehouse, selected, onSelect, canScan }: { warehouse: string; selected: string; onSelect: (id: string) => void; canScan: boolean }) {
  const qc = useQueryClient()
  const carriers = useReturnCarriers()
  const [carrier, setCarrier] = useState('')
  const [courier, setCourier] = useState('')
  const [note, setNote] = useState('')
  const list = useQuery({ queryKey: ['returns', 'sessions'], queryFn: () => get<HandoverSession[]>('/returns/sessions', { open_only: true }) })
  const open = (list.data ?? []).filter((s) => String(s.warehouse_id) === warehouse)
  const detail = useQuery({ queryKey: ['returns', 'session', selected], queryFn: () => get<HandoverSession>(`/returns/sessions/${selected}`), enabled: !!selected })
  const create = useMutation({ meta: { success: 'Đã mở phiên nhận hàng hoàn.' },
    mutationFn: () => post<HandoverSession>('/returns/sessions', { warehouse_id: Number(warehouse), carrier_id: carrier || null, courier_name: courier, note }),
    onSuccess: (s) => { setCourier(''); setNote(''); onSelect(s.id); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const close = useMutation({ meta: { success: 'Đã đóng phiên nhận hàng hoàn.' },
    mutationFn: () => post(`/returns/sessions/${selected}/close`),
    onSuccess: () => { onSelect(''); void qc.invalidateQueries({ queryKey: ['returns'] }) },
  })
  const s = selected ? detail.data : undefined
  return (
    <Card title="Phiên nhận bàn giao từ vận chuyển (tùy chọn)">
      <div className="space-y-3 text-sm">
        {open.length > 0 && (
          <Field label="Phiên đang mở tại kho này">
            <select value={selected} onChange={(e) => onSelect(e.target.value)}>
              <option value="">— Không dùng phiên —</option>
              {open.map((x) => <option key={x.id} value={x.id}>{fmtDateTime(x.started_at)} · {x.carrier_name || 'Nhiều hãng'} · {x.courier_name || 'chưa ghi người giao'} · {x.parcels} kiện</option>)}
            </select>
          </Field>
        )}
        {!selected && (
          <div className="grid gap-2 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end">
            <Field label="Hãng"><select value={carrier} onChange={(e) => setCarrier(e.target.value)}><option value="">— Không ràng buộc —</option>{(carriers.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>
            <Field label="Người giao hàng"><input value={courier} maxLength={200} onChange={(e) => setCourier(e.target.value)} /></Field>
            <Field label="Ghi chú"><input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
            <Button variant="secondary" disabled={!warehouse || !canScan} loading={create.isPending} onClick={() => create.mutate()}>Mở phiên</Button>
          </div>
        )}
        <ErrorBox error={create.error ?? close.error ?? detail.error} />
        {s && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>Đang quét vào phiên: <b>{s.carrier_name || 'Nhiều hãng'}</b> · {s.courier_name || '—'} · <b>{fmtNum(s.parcels)}</b> kiện</span>
              <Button size="sm" loading={close.isPending} onClick={() => close.mutate()}>Kết thúc phiên</Button>
            </div>
            {(s.receipts?.length ?? 0) > 0 && (
              <Table head={[{ label: 'Giờ' }, { label: 'Mã' }, { label: 'Đối chiếu' }]}>
                {s.receipts!.map((r) => <tr key={r.id}><Td className="num whitespace-nowrap">{fmtDateTime(r.received_at)}</Td><Td className="font-mono">{r.tracking_code || r.order_code}</Td><Td><Badge tone={r.match_state === 'matched' ? 'green' : 'amber'}>{MATCH_NAME[r.match_state] ?? r.match_state}</Badge></Td></tr>)}
              </Table>
            )}
            <EvidenceList media={s.media ?? []} owner={{ session_id: s.id }} canUpload onUploaded={() => void detail.refetch()} />
          </div>
        )}
      </div>
    </Card>
  )
}
