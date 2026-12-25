// "Biên bản bàn giao hàng lỗi": a printable A4 record of defective goods handed back to one workshop.
// It only documents: it never moves a case quantity. Run "Hoàn trả xưởng" on each case separately and quote the record code
// as the document reference.
import { useMutation, useQuery } from '@tanstack/react-query'
import { FileText, Printer } from 'lucide-react'
import { useState } from 'react'
import { get, post } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { esc, printDocument } from '../lib/print'
import { today } from './production-parts'
import { useCapabilities, useRefresh } from './production-quality-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Spinner, Table, Td } from './ui'

export interface HandoverLine { case_id: string; case_code: string; sku: string; color: string; size: string; qty: number; reasons: string; severity: string; order_code: string; receipt_number: string; standard: string }
export interface Handover { id: string; code: string; supplier: string; handed_date: string; handed_by: string; received_by: string; note: string; total_qty: number; created_by_name: string; lines: HandoverLine[] }
interface HandoverRow { id: string; code: string; supplier: string; handed_date: string; handed_by: string; received_by: string; lines: number; qty: number; created_by_name: string }
interface Candidate { case_id: string; case_code: string; sku: string; color: string; size: string; available: number; reasons: string; severity: string; order_code: string; receipt_number: string; status: string }

export function printHandover(h: Handover) {
  const rows = h.lines.map((l, i) => `<tr><td class="n">${i + 1}</td><td>${esc(l.sku)}</td><td>${esc(l.color)}</td><td>${esc(l.size)}</td><td class="n">${l.qty}</td><td>${esc(l.reasons)}${l.severity ? ` (${esc(l.severity)})` : ''}</td><td>${esc(l.case_code)}</td><td>${esc(l.order_code || l.receipt_number)}</td></tr>`).join('')
  printDocument(`Biên bản bàn giao ${h.code}`, `<h1>BIÊN BẢN BÀN GIAO HÀNG LỖI</h1><p style="text-align:center">Số ${esc(h.code)} · Ngày ${esc(fmtDate(h.handed_date))}</p>
<p><b>Xưởng nhận hàng:</b> ${esc(h.supplier)}</p><p><b>Người giao:</b> ${esc(h.handed_by) || '…………………'} &nbsp; <b>Người nhận:</b> ${esc(h.received_by) || '…………………'}</p>${h.note ? `<p><b>Ghi chú:</b> ${esc(h.note)}</p>` : ''}
<table><tr><th class="n">STT</th><th>Mã</th><th>Màu</th><th>Size</th><th class="n">Số lượng</th><th>Lỗi</th><th>Case</th><th>Lệnh / phiếu</th></tr>${rows}
<tr><td colspan="4"><b>Tổng cộng</b></td><td class="n"><b>${h.total_qty}</b></td><td colspan="3"></td></tr></table>
<p class="muted">Biên bản chỉ ghi nhận việc bàn giao. Số lượng trên hồ sơ hàng lỗi thay đổi khi thực hiện thao tác “Hoàn trả xưởng”.</p>
<div class="sign"><div><b>Người giao</b><br><i>(ký, ghi rõ họ tên)</i><br><br><br>${esc(h.handed_by)}</div><div><b>Người nhận (xưởng)</b><br><i>(ký, ghi rõ họ tên)</i><br><br><br>${esc(h.received_by)}</div></div>`)
}

/** The list of records already made, plus the button that makes a new one. */
export function HandoverCard({ suppliers }: { suppliers: string[] }) {
  const can = useCapabilities()
  const [open, setOpen] = useState(false)
  const [view, setView] = useState<string | null>(null)
  const list = useQuery({ queryKey: ['production', 'handovers'], queryFn: () => get<{ items: HandoverRow[] }>('/production/defect-handovers') })
  return (
    <>
      <Card title="Biên bản bàn giao hàng lỗi" description="Phiếu in A4 liệt kê hàng lỗi giao lại cho một xưởng."
        actions={can('defect_handle') ? <Button type="button" size="sm" onClick={() => setOpen(true)}><FileText className="h-4 w-4" />Lập biên bản</Button> : undefined} padded={false}>
        <ErrorBox error={list.error} />
        {list.isLoading && <Spinner />}
        {list.data && (!list.data.items.length ? <div className="p-4"><Empty>Chưa có biên bản bàn giao nào.</Empty></div> : (
          <Table paginate unit="biên bản" pageParam="ho" head={[{ label: 'Số' }, { label: 'Xưởng nhận' }, { label: 'Ngày' }, { label: 'Người giao → nhận' }, { label: 'Dòng', right: true }, { label: 'Số lượng', right: true }, { label: '' }]}>
            {list.data.items.map((h) => (
              <tr key={h.id}><Td><button type="button" className="font-semibold text-brand-700 underline" onClick={() => setView(h.id)}>{h.code}</button></Td><Td>{h.supplier}</Td><Td>{fmtDate(h.handed_date)}</Td>
                <Td className="text-xs">{h.handed_by || '—'} → {h.received_by || '—'}</Td><Td right>{h.lines}</Td><Td right>{fmtNum(h.qty)}</Td><Td right><Button size="sm" variant="ghost" onClick={() => setView(h.id)}>Xem / in</Button></Td></tr>
            ))}
          </Table>
        ))}
      </Card>
      {open && <CreateModal suppliers={suppliers} onClose={() => setOpen(false)} onDone={(id) => { setOpen(false); setView(id) }} />}
      {view && <ViewModal id={view} onClose={() => setView(null)} />}
    </>
  )
}

function CreateModal({ suppliers, onClose, onDone }: { suppliers: string[]; onClose: () => void; onDone: (id: string) => void }) {
  const refresh = useRefresh()
  const [supplier, setSupplier] = useState(suppliers.length === 1 ? suppliers[0] : '')
  const [day, setDay] = useState(today())
  const [by, setBy] = useState('')
  const [to, setTo] = useState('')
  const [note, setNote] = useState('')
  const [qty, setQty] = useState<Record<string, string>>({})
  const cand = useQuery({ queryKey: ['production', 'handover-candidates', supplier], queryFn: () => get<{ items: Candidate[] }>('/production/defect-cases/handover-candidates', { supplier }), enabled: !!supplier })
  const lines = (cand.data?.items ?? []).map((c) => ({ case_id: c.case_id, qty: Math.max(0, Math.floor(Number(qty[c.case_id]) || 0)), max: c.available })).filter((l) => l.qty > 0)
  const over = lines.some((l) => l.qty > l.max)
  const save = useMutation({ meta: { success: 'Đã lập biên bản bàn giao.' },
    mutationFn: () => post<Handover>('/production/defect-handovers', { supplier, handed_date: day, handed_by: by.trim(), received_by: to.trim(), note: note.trim(), lines: lines.map(({ case_id, qty: n }) => ({ case_id, qty: n })) }),
    onSuccess: (h) => { refresh(); onDone(h.id) } })
  return (
    <Modal open wide title="Lập biên bản bàn giao hàng lỗi" onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} disabled={!supplier || !lines.length || over} onClick={() => save.mutate()}>Lập biên bản ({fmtNum(lines.reduce((n, l) => n + l.qty, 0))} sản phẩm)</Button></>}>
      <div className="space-y-3 text-sm">
        <Notice tone="info">Biên bản chỉ để in và ký nhận. Muốn trừ số lượng hàng lỗi trên hồ sơ, vào từng case và chạy “Hoàn trả xưởng”, ghi số biên bản làm số chứng từ. Biên bản không trừ số lượng đã lập trước đó: cùng một hàng có thể xuất hiện ở hai biên bản cho đến khi chạy “Hoàn trả xưởng”.</Notice>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Xưởng nhận hàng" required><select value={supplier} onChange={(e) => { setSupplier(e.target.value); setQty({}) }}><option value="">Chọn xưởng</option>{suppliers.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Ngày bàn giao" required><input type="date" max={today()} value={day} onChange={(e) => setDay(e.target.value)} /></Field>
          <Field label="Người giao"><input value={by} maxLength={200} onChange={(e) => setBy(e.target.value)} /></Field>
          <Field label="Người nhận (xưởng)"><input value={to} maxLength={200} onChange={(e) => setTo(e.target.value)} /></Field>
        </div>
        <Field label="Ghi chú"><input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} /></Field>
        {!supplier ? <p className="text-ink-500">Chọn xưởng để xem hàng lỗi đang giữ tại kho.</p> : cand.isLoading ? <Spinner /> : !cand.data?.items.length ? <Empty>Xưởng này không có hàng lỗi đang giữ tại kho.</Empty> : (
          <Table head={[{ label: 'Case' }, { label: 'Mã · màu · size' }, { label: 'Lỗi' }, { label: 'Đang giữ', right: true }, { label: 'Bàn giao', right: true }]}>
            {cand.data.items.map((c) => (
              <tr key={c.case_id}><Td><b>{c.case_code}</b><div className="text-xs text-ink-500">{c.order_code || c.receipt_number}</div></Td><Td>{c.sku} · {c.color} · {c.size}</Td>
                <Td className="text-xs">{c.reasons}{c.severity && <Badge tone="gray" icon={false}>{c.severity}</Badge>}</Td><Td right>{fmtNum(c.available)}</Td>
                <Td right><input aria-label={`Số lượng bàn giao ${c.case_code}`} inputMode="numeric" className="num !w-20 text-right" value={qty[c.case_id] ?? ''} aria-invalid={Number(qty[c.case_id]) > c.available || undefined}
                  onChange={(e) => setQty({ ...qty, [c.case_id]: e.target.value.replace(/\D/g, '') })} /></Td></tr>
            ))}
          </Table>
        )}
        {over && <p role="alert" className="text-danger">Có dòng bàn giao nhiều hơn số đang giữ tại kho.</p>}
        <ErrorBox error={cand.error ?? save.error} />
      </div>
    </Modal>
  )
}

function ViewModal({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['production', 'handover', id], queryFn: () => get<Handover>(`/production/defect-handovers/${id}`) })
  const h = q.data
  return (
    <Modal open wide title={h ? `Biên bản ${h.code}` : 'Biên bản bàn giao'} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button>{h && <Button onClick={() => printHandover(h)}><Printer className="h-4 w-4" />In / lưu PDF</Button>}</>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} />
      {h && (
        <div className="space-y-3 text-sm">
          <p><b>{h.supplier}</b> · ngày {fmtDate(h.handed_date)} · giao: {h.handed_by || '—'} · nhận: {h.received_by || '—'} · lập bởi {h.created_by_name}</p>
          {h.note && <p>Ghi chú: {h.note}</p>}
          <Table head={[{ label: 'Case' }, { label: 'Mã · màu · size' }, { label: 'Lỗi' }, { label: 'Số lượng', right: true }]}>
            {h.lines.map((l) => <tr key={l.case_id}><Td>{l.case_code}</Td><Td>{l.sku} · {l.color} · {l.size}</Td><Td className="text-xs">{l.reasons}{l.severity && ` (${l.severity})`}</Td><Td right>{fmtNum(l.qty)}</Td></tr>)}
          </Table>
          <p className="font-semibold">Tổng: {fmtNum(h.total_qty)} sản phẩm</p>
        </div>
      )}
    </Modal>
  )
}
