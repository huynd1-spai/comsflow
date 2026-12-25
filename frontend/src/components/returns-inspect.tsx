/** Inspection of a return: count every SKU and state the condition, for the whole case or one parcel. Plus the ERP extra:
 * what to do with the goods, and putting good units back into stock. */
import { useMutation } from '@tanstack/react-query'
import { PackagePlus } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, post, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Badge, Button, ErrorBox, Field, Notice, Table, Td, toastResult, useConfirm } from './ui'
import { newRequestId } from './wms-scanner'
import { useReturnWarehouses, useReturnsConfig } from './returns-parts'
import { fmtDateTime, labelOf, type Disposition, type ReturnCase } from './returns-model'

interface Line { id: number; quantity: string; condition: string; good: string }

export function InspectionEditor({ c, onSaved, onConflict }: { c: ReturnCase; onSaved: (next: ReturnCase) => void; onConflict: () => void }) {
  const cfg = useReturnsConfig()
  const items = useMemo(() => c.items.filter((i) => i.active), [c.items])
  const parcels = c.parcels.filter((p) => p.active)
  const received = parcels.filter((p) => p.received_at)
  const hasEvidence = received.length > 0 || c.receipts.some((r) => r.active && r.match_state === 'matched')
  const wholeAllowed = !c.no_physical_return && hasEvidence && received.length === parcels.length
  const [parcel, setParcel] = useState(wholeAllowed ? '' : received[0]?.id ?? '')
  const [condition, setCondition] = useState('')
  const [lines, setLines] = useState<Line[]>([])
  const [location, setLocation] = useState(c.location)
  const [note, setNote] = useState('')
  const [warnings, setWarnings] = useState<string[]>([])
  const attempt = useRef({ body: '', id: '' })

  // a different case or parcel starts from a blank count: nothing is pre-confirmed
  useEffect(() => {
    setLines(items.map((i) => ({ id: i.id, quantity: '', condition: '', good: '' })))
    setCondition(''); setNote('')
  }, [c.id, parcel, items.length])

  const setLine = (id: number, patch: Partial<Line>) => setLines((list) => list.map((l) => (l.id === id ? { ...l, ...patch } : l)))
  const allFull = () => { setCondition('full'); setLines(items.map((i) => ({ id: i.id, quantity: String(i.qty_expected), condition: '', good: '' }))) }
  const allZero = () => { setCondition('empty'); setLines(items.map((i) => ({ id: i.id, quantity: '0', condition: '', good: '' }))) }
  const complete = !!condition && lines.length === items.length && lines.every((l) => /^\d+$/.test(l.quantity)) && note.trim().length >= 3

  const save = useMutation({
    mutationFn: () => {
      const body = {
        version: c.version, parcel_id: parcel || null, condition, location, note,
        items: lines.map((l) => ({ id: l.id, quantity: Number(l.quantity), condition: l.condition || null, qty_good: l.good.trim() === '' ? null : Number(l.good) })),
      }
      // the same content keeps its request id, so a resend after a lost answer is not saved twice
      const text = JSON.stringify(body)
      if (attempt.current.body !== text) attempt.current = { body: text, id: newRequestId() }
      return post<{ case: ReturnCase; warnings: string[] }>(`/returns/cases/${c.id}/inspection`, { ...body, request_id: attempt.current.id })
    },
    onSuccess: (r) => { setWarnings(r.warnings); onSaved(r.case) },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) onConflict() },
  })

  if (!items.length) return <Notice tone="warning">Hồ sơ chưa có dòng SKU. Quản lý thêm dòng hàng (mục Xử lý hậu mãi) hoặc nhập file hoàn của sàn trước khi kiểm.</Notice>
  if (!hasEvidence) return <Notice tone="info">Kiện chưa được nhận tại kho. Quét nhận kiện trước khi kiểm.</Notice>

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Phạm vi kiểm">
          <select value={parcel} onChange={(e) => setParcel(e.target.value)}>
            <option value="" disabled={!wholeAllowed}>Toàn bộ hồ sơ{wholeAllowed ? '' : ' (cần nhận đủ mọi kiện)'}</option>
            {received.map((p) => <option key={p.id} value={p.id}>Riêng kiện {p.tracking_code}</option>)}
          </select>
        </Field>
        <Field label="Tình trạng *">
          <select value={condition} onChange={(e) => setCondition(e.target.value)}>
            <option value="">— Chọn tình trạng —</option>
            {(cfg.data?.conditions ?? []).map((x) => <option key={x.code} value={x.code}>{x.label}</option>)}
          </select>
        </Field>
      </div>
      {parcel && <Notice tone="info">Đang kiểm riêng một kiện: nhập đúng số có trong kiện này (SKU không có trong kiện ghi 0). Hồ sơ chỉ hoàn tất khi mọi kiện đã kiểm.</Notice>}
      <div className="flex flex-wrap gap-2">
        {!parcel && <Button type="button" size="sm" variant="secondary" onClick={allFull}>Đếm đủ: mọi SKU đúng số cần nhận</Button>}
        <Button type="button" size="sm" variant="ghost" onClick={allZero}>Kiện rỗng</Button>
      </div>
      <Table head={[{ label: 'Sản phẩm' }, { label: 'Cần nhận', right: true }, { label: 'Thực nhận *' }, { label: 'Tình trạng riêng (nếu khác)' }, { label: 'Trong đó hàng tốt' }]}>
        {items.map((i) => {
          const l = lines.find((x) => x.id === i.id)
          if (!l) return null
          return (
            <tr key={i.id}>
              <Td><b>{i.product_code}</b>{i.variation && <span className="text-ink-500"> · {i.variation}</span>}<div className="text-xs text-ink-500">{i.name !== i.product_code ? i.name : ''}</div></Td>
              <Td right>{fmtNum(i.qty_expected)}</Td>
              <Td><input type="number" min={0} className="!w-24 !text-lg" aria-label={`Thực nhận ${i.product_code}`} value={l.quantity} onChange={(e) => setLine(i.id, { quantity: e.target.value })} /></Td>
              <Td>
                <select aria-label={`Tình trạng ${i.product_code}`} value={l.condition} onChange={(e) => setLine(i.id, { condition: e.target.value })}>
                  <option value="">Theo tình trạng chung</option>{(cfg.data?.conditions ?? []).map((x) => <option key={x.code} value={x.code}>{x.label}</option>)}
                </select>
              </Td>
              <Td><input type="number" min={0} className="!w-24" aria-label={`Hàng tốt ${i.product_code}`} value={l.good} placeholder="tự tính" onChange={(e) => setLine(i.id, { good: e.target.value })} /></Td>
            </tr>
          )
        })}
      </Table>
      <p className="text-xs text-ink-500">“Hàng tốt” dùng cho việc nhập lại kho. Để trống: bằng số thực nhận nếu tình trạng cho phép nhập kho, ngược lại bằng 0.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Vị trí để hàng"><input value={location} maxLength={200} onChange={(e) => setLocation(e.target.value)} placeholder="Kệ / khu vực" /></Field>
        <Field label="Ghi chú kiểm hàng * (ít nhất 3 ký tự)"><input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} /></Field>
      </div>
      <ErrorBox error={save.error} />
      {warnings.map((w) => <Notice key={w} tone="warning">{w}</Notice>)}
      <Button loading={save.isPending} disabled={!complete} onClick={() => save.mutate()}>Lưu kết quả kiểm</Button>
      {c.inspections.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">Lịch sử kiểm ({c.inspections.length})</summary>
          <ul className="mt-2 divide-y divide-ink-100">
            {c.inspections.map((x) => <li key={x.id} className="py-1.5">{fmtDateTime(x.at)} · {x.by} · <b>{x.condition_label}</b>{x.parcel_id ? ` · kiện ${parcels.find((p) => p.id === x.parcel_id)?.tracking_code ?? ''}` : ' · toàn hồ sơ'} · {x.note}</li>)}
          </ul>
        </details>
      )}
    </div>
  )
}

export function DispositionPanel({ c, canWrite, onSaved, onConflict }: { c: ReturnCase; canWrite: boolean; onSaved: (next: ReturnCase) => void; onConflict: () => void }) {
  const [ask, askDialog] = useConfirm()
  const cfg = useReturnsConfig()
  const warehouses = useReturnWarehouses()
  const [target, setTarget] = useState('')
  const setInfo = toastResult
  const items = c.items.filter((i) => i.active)
  const fail = (e: unknown) => { if (e instanceof ApiError && e.status === 409) onConflict() }
  const choose = useMutation({
    mutationFn: (v: { id: number; disposition: Disposition }) => put<ReturnCase>(`/returns/cases/${c.id}/dispositions`, { version: c.version, items: [v] }),
    onSuccess: (r) => onSaved(r), onError: fail,
  })
  const restock = useMutation({
    mutationFn: (itemId: number) => post<{ restock: { qty: number }; case: ReturnCase }>(`/returns/cases/${c.id}/items/${itemId}/restock`, { version: c.version, warehouse_id: target ? Number(target) : null }),
    onSuccess: (r) => { setInfo(`Đã nhập lại kho ${fmtNum(r.restock.qty)} sản phẩm.`); onSaved(r.case) }, onError: fail,
  })
  if (c.inspection_status === 'pending') return <p className="text-sm text-ink-500">Chưa kiểm hàng.</p>
  return (
    <div className="space-y-3">
      {canWrite && (
        <Field label="Kho nhập lại" className="sm:w-64">
          <select value={target} onChange={(e) => setTarget(e.target.value)}><option value="">Kho của hồ sơ</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>
        </Field>
      )}
      <Table head={[{ label: 'Sản phẩm' }, { label: 'Thực nhận', right: true }, { label: 'Tốt / hỏng / thiếu' }, { label: 'Hướng xử lý' }, { label: 'Đã nhập kho', right: true }, { label: '' }]}>
        {items.map((i) => (
          <tr key={i.id}>
            <Td><b>{i.product_code}</b>{i.variation && ` · ${i.variation}`}{i.condition_label && <div><Badge tone={i.restockable ? 'green' : 'amber'}>{i.condition_label}</Badge></div>}</Td>
            <Td right>{i.qty_received == null ? '—' : fmtNum(i.qty_received)}</Td>
            <Td className="num">{i.qty_good} / {i.qty_damaged} / {i.qty_missing}</Td>
            <Td>
              {canWrite ? (
                <select aria-label={`Hướng xử lý ${i.product_code}`} value={i.disposition} disabled={choose.isPending} onChange={(e) => choose.mutate({ id: i.id, disposition: e.target.value as Disposition })}>
                  {(cfg.data?.dispositions ?? []).map((d) => <option key={d.value} value={d.value} disabled={d.value === 'pending'}>{d.label}</option>)}
                </select>
              ) : labelOf(cfg.data?.dispositions, i.disposition)}
            </Td>
            <Td right>{fmtNum(i.restocked_qty)}</Td>
            <Td>{canWrite && i.restock_remaining > 0 && !c.inspection_partial && <Button size="sm" loading={restock.isPending && restock.variables === i.id} onClick={() => ask({ title: 'Nhập lại kho?', confirmLabel: `Nhập kho ${i.restock_remaining}`, body: <>Ghi nhập <b>{i.restock_remaining}</b> sản phẩm đạt của dòng này vào sổ kho. Tồn kho sẽ tăng ngay.</>, onConfirm: () => restock.mutate(i.id) })}><PackagePlus className="h-4 w-4" />Nhập kho {i.restock_remaining}</Button>}</Td>
          </tr>
        ))}
      </Table>
      <ErrorBox error={choose.error ?? restock.error} />
      <p className="text-xs text-ink-500">Nhập lại kho là thao tác riêng, ghi vào sổ tồn kho chung; không bắt buộc để hoàn tất hồ sơ và không bao giờ vượt số hàng tốt.</p>
      {askDialog}
    </div>
  )
}
