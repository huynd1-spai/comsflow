import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Boxes, CheckCircle2, Lock } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Field, Modal, Notice, Table, Td } from './ui'
import { ClaimBadge, DispositionBadge, StatusBadge } from './returns-parts'
import { CLAIM_NAME, DISP_NAME, errText, fmtDateTime, SOURCE_NAME, type ClaimStatus, type Disposition, type ReturnCase, type ReturnItem } from './returns-model'
import { post, put } from '../lib/api'
import { fmtDate, fmtVnd } from '../lib/format'

const CHOICES: Disposition[] = ['restock', 'repair', 'scrap', 'supplier', 'claim']

/** Aftercare of one inspected case: disposition per line, restock, carrier claim, resolve / close, history. */
export function AftercareDetail({ c, canWrite, onChanged }: { c: ReturnCase; canWrite: boolean; onChanged: () => void }) {
  const qc = useQueryClient()
  const [msg, setMsg] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null)
  const [claim, setClaim] = useState({ amount: '', note: '', evidence: '' })
  const [decisionNote, setDecisionNote] = useState('')
  const [paid, setPaid] = useState('')
  const [restockQty, setRestockQty] = useState<Record<number, string>>({})
  const [confirm, setConfirm] = useState<'close' | null>(null)
  const after = (text: string) => { setMsg({ tone: 'success', text }); void qc.invalidateQueries({ queryKey: ['returns'] }); onChanged() }
  const fail = (e: unknown) => setMsg({ tone: 'danger', text: errText(e) })
  const base = `/returns/cases/${c.id}`

  const dispose = useMutation({ mutationFn: (v: { id: number; disposition: Disposition }) => put<ReturnCase>(`${base}/dispositions`, { version: c.version, items: [v] }), onSuccess: () => after('Đã cập nhật hướng xử lý.'), onError: fail })
  const restock = useMutation({
    mutationFn: (v: { id: number; qty?: number }) => post(`${base}/items/${v.id}/restock`, { version: c.version, qty: v.qty }),
    onSuccess: () => after('Đã nhập lại kho và ghi vào sổ kho chung.'), onError: fail,
  })
  const transition = useMutation({ mutationFn: (p: string) => post<ReturnCase>(`${base}/${p}`, { version: c.version }), onSuccess: (_r, p) => { setConfirm(null); after(p === 'close' ? 'Đã đóng hồ sơ.' : p === 'resolve' ? 'Đã đánh dấu xử lý xong.' : 'Đã mở lại hồ sơ.') }, onError: (e) => { setConfirm(null); fail(e) } })
  const fileClaim = useMutation({
    mutationFn: () => post(`${base}/claim`, { version: c.version, amount: Number(claim.amount), note: claim.note, evidence: claim.evidence }),
    onSuccess: () => { setClaim({ amount: '', note: '', evidence: '' }); after('Đã ghi nhận khiếu nại đơn vị vận chuyển.') }, onError: fail,
  })
  const decide = useMutation({ mutationFn: (d: 'approved' | 'rejected') => post(`${base}/claim/decision`, { version: c.version, decision: d, note: decisionNote }), onSuccess: () => { setDecisionNote(''); after('Đã ghi nhận kết quả khiếu nại.') }, onError: fail })
  const pay = useMutation({ mutationFn: () => post(`${base}/claim/paid`, { version: c.version, paid_amount: paid ? Number(paid) : null }), onSuccess: () => { setPaid(''); after('Đã ghi nhận tiền bồi thường.') }, onError: fail })

  const locked = c.status === 'closed' || c.status === 'cancelled'
  const decidable = canWrite && c.status === 'inspected'
  const claimable = canWrite && !locked && c.status !== 'expected'
  const busy = dispose.isPending || restock.isPending || transition.isPending || fileClaim.isPending || decide.isPending || pay.isPending
  const optionsFor = (it: ReturnItem): Disposition[] => CHOICES.filter((d) => d !== 'restock' || it.restockable)
  const claimOk = Number(claim.amount) > 0 && claim.note.trim().length > 0

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-center gap-2"><h2 className="text-lg font-bold">{c.number}</h2><StatusBadge status={c.status} /><ClaimBadge status={c.claim_status} />{c.unmatched && <Badge tone="red">Kiện ngoài dự kiến</Badge>}</div>
        <div className="mt-1 text-sm text-ink-700">Vận đơn <span className="font-mono font-medium">{c.tracking_code || '—'}</span> · Đơn {c.order_number || '—'} · {c.carrier || 'Chưa rõ ĐVVC'} · Lý do: {c.reason_label ?? 'chưa rõ'}</div>
        <div className="text-xs text-ink-500">Ngày hoàn {fmtDate(c.return_date)} · Nhận {fmtDateTime(c.received_at)} · Kiểm xong {fmtDateTime(c.inspected_at)} · Nguồn: {SOURCE_NAME[c.source] ?? c.source}</div>
        {c.note && <div className="mt-2 rounded-lg bg-ink-50 p-2 text-sm">{c.note}</div>}
        {locked && <div className="mt-3"><Notice tone="info"><span className="inline-flex items-center gap-1"><Lock className="h-4 w-4" />Hồ sơ {c.status === 'closed' ? 'đã đóng' : 'đã hủy'}, không thể chỉnh sửa.</span></Notice></div>}
        {!locked && c.status !== 'inspected' && c.status !== 'resolved' && <div className="mt-3"><Notice tone="warning">Hồ sơ đang ở trạng thái “{c.status_label}”: hoàn tất kiểm đếm ở <Link className="underline" to={`/returns/inspection?case=${c.id}`}>Trạm kiểm đếm</Link> trước khi chọn hướng xử lý.</Notice></div>}
      </Card>

      <Card title="Hướng xử lý từng dòng hàng" padded={false}>
        <Table head={[{ label: 'Sản phẩm' }, { label: 'Dự kiến', right: true }, { label: 'Tốt', right: true }, { label: 'Hỏng', right: true }, { label: 'Thiếu', right: true }, { label: 'Tình trạng' }, { label: 'Hướng xử lý' }, { label: 'Nhập kho' }]}>
          {c.items.map((it) => (
            <tr key={it.id}>
              <Td><div className="font-medium">{it.product_code}</div><div className="text-xs text-ink-500">{it.variation || '—'}</div></Td>
              <Td right>{it.qty_expected}</Td><Td right>{it.qty_good}</Td><Td right>{it.qty_damaged}</Td><Td right>{it.qty_missing}</Td>
              <Td>{it.condition_label ?? '—'}{it.restockable && <div className="text-xs text-emerald-700">Được nhập lại kho</div>}</Td>
              <Td>
                {decidable && it.restocked_qty === 0 ? (
                  <select className="!w-44" value={it.disposition === 'pending' ? '' : it.disposition} aria-label={`Hướng xử lý ${it.product_code}`} disabled={busy}
                    onChange={(e) => e.target.value && dispose.mutate({ id: it.id, disposition: e.target.value as Disposition })}>
                    <option value="">— Chưa quyết định —</option>
                    {optionsFor(it).map((d) => <option key={d} value={d}>{DISP_NAME[d]}</option>)}
                  </select>
                ) : <DispositionBadge value={it.disposition} />}
              </Td>
              <Td>
                <div className="num text-xs text-ink-500">{it.restocked_qty}/{it.qty_good}</div>
                {decidable && it.restock_remaining > 0 && (
                  <div className="mt-1 flex items-center gap-1">
                    <input type="number" min={1} max={it.restock_remaining} className="!w-16 text-right" aria-label={`Số lượng nhập kho ${it.product_code}`} placeholder={String(it.restock_remaining)}
                      value={restockQty[it.id] ?? ''} onChange={(e) => setRestockQty({ ...restockQty, [it.id]: e.target.value })} />
                    <Button size="sm" disabled={busy} onClick={() => restock.mutate({ id: it.id, qty: restockQty[it.id] ? Number(restockQty[it.id]) : undefined })}><Boxes className="h-4 w-4" />Nhập kho</Button>
                  </div>
                )}
              </Td>
            </tr>
          ))}
        </Table>
        <div className="border-t border-ink-100 px-4 py-2 text-xs text-ink-500">Nhập lại kho chỉ áp dụng cho dòng có tình trạng được phép nhập kho; số lượng không vượt quá số hàng tốt và mỗi lần nhập được ghi một lần vào sổ kho chung (không bị cộng đôi khi bấm lại).</div>
      </Card>

      <Card title="Khiếu nại đơn vị vận chuyển">
        {c.claim_status === 'none' || c.claim_status === 'rejected' ? (
          <div className="space-y-3">
            {c.claim_status === 'rejected' && <Notice tone="warning">Khiếu nại trước đã bị từ chối ({c.claim_amount > 0 ? fmtVnd(c.claim_amount) : ''}). Có thể gửi lại với bằng chứng bổ sung.</Notice>}
            {claimable ? (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <Field label="Số tiền khiếu nại (₫)"><input type="number" min={0} value={claim.amount} onChange={(e) => setClaim({ ...claim, amount: e.target.value })} /></Field>
                <Field label="Lý do / nội dung"><input value={claim.note} onChange={(e) => setClaim({ ...claim, note: e.target.value })} placeholder="VD: hộp rách, hàng ướt" /></Field>
                <Field label="Bằng chứng (ghi chú)" hint="Chưa tải ảnh lên hệ thống: ghi mã ảnh / biên bản."><input value={claim.evidence} onChange={(e) => setClaim({ ...claim, evidence: e.target.value })} /></Field>
                <div className="sm:col-span-3"><Button disabled={!claimOk || busy} loading={fileClaim.isPending} onClick={() => fileClaim.mutate()}>Gửi khiếu nại</Button></div>
              </div>
            ) : <div className="text-sm text-ink-500">Chưa có khiếu nại.</div>}
          </div>
        ) : (
          <div className="space-y-3 text-sm">
            <div className="flex flex-wrap items-center gap-3"><ClaimBadge status={c.claim_status} /><span>Số tiền khiếu nại <b className="num">{fmtVnd(c.claim_amount)}</b></span>
              {c.claim_status === 'paid' && <span>Đã bồi thường <b className="num">{fmtVnd(c.claim_paid_amount)}</b></span>}</div>
            {c.claim_note && <div className="whitespace-pre-line text-ink-700">{c.claim_note}</div>}
            {c.claim_evidence && <div className="text-xs text-ink-500">Bằng chứng: {c.claim_evidence}</div>}
            {claimable && c.claim_status === 'filed' && (
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Ghi chú kết quả" className="min-w-60 flex-1"><input value={decisionNote} onChange={(e) => setDecisionNote(e.target.value)} /></Field>
                <Button variant="secondary" disabled={busy} onClick={() => decide.mutate('approved')}>Được chấp nhận</Button>
                <Button variant="danger" disabled={busy} onClick={() => decide.mutate('rejected')}>Bị từ chối</Button>
              </div>
            )}
            {claimable && c.claim_status === 'approved' && (
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Số tiền thực nhận (₫)" hint="Để trống = đúng số tiền khiếu nại."><input type="number" min={0} value={paid} onChange={(e) => setPaid(e.target.value)} /></Field>
                <Button disabled={busy} loading={pay.isPending} onClick={() => pay.mutate()}>Ghi nhận đã bồi thường</Button>
              </div>
            )}
          </div>
        )}
        <div className="mt-2 text-xs text-ink-500">Trạng thái: {(Object.keys(CLAIM_NAME) as ClaimStatus[]).map((k) => (k === c.claim_status ? `[${CLAIM_NAME[k]}]` : CLAIM_NAME[k])).join(' → ')}</div>
      </Card>

      {msg && <Notice tone={msg.tone}>{msg.text}</Notice>}
      {canWrite && !locked && (
        <div className="flex flex-wrap gap-2">
          {c.status === 'inspected' && <Button loading={transition.isPending} disabled={busy} onClick={() => transition.mutate('resolve')}><CheckCircle2 className="h-4 w-4" />Đánh dấu đã xử lý</Button>}
          {c.status === 'resolved' && <Button disabled={busy} onClick={() => setConfirm('close')}><Lock className="h-4 w-4" />Đóng hồ sơ</Button>}
          {c.status === 'resolved' && <Button variant="secondary" disabled={busy} onClick={() => transition.mutate('reopen')}>Mở lại để chỉnh sửa</Button>}
        </div>
      )}

      <Card title="Lịch sử xử lý" padded={false}>
        {!c.events?.length ? <div className="p-4 text-sm text-ink-500">Chưa có lịch sử.</div> : (
          <ul className="divide-y divide-ink-100 text-sm">{c.events.map((e) => <li key={e.id} className="flex flex-wrap justify-between gap-2 px-4 py-2"><span>{e.message}</span><span className="text-xs text-ink-500">{fmtDateTime(e.at)}</span></li>)}</ul>
        )}
      </Card>

      <Modal open={confirm === 'close'} title="Đóng hồ sơ hoàn" onClose={() => setConfirm(null)}
        footer={<><Button variant="secondary" onClick={() => setConfirm(null)}>Để sau</Button><Button loading={transition.isPending} onClick={() => transition.mutate('close')}>Đóng hồ sơ</Button></>}>
        <p className="text-sm">Hồ sơ <b>{c.number}</b> sẽ chuyển sang “Đã đóng” và <b>không thể sửa nữa</b>. Lịch sử, số liệu kiểm đếm và các lần nhập kho được giữ nguyên; không có dữ liệu nào bị xóa.</p>
      </Modal>
    </div>
  )
}
