/** One return case: source facts, parcels, goods, internal processing, claims, evidence and history. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Plus } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, get, post, put } from '../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../lib/format'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, Copyable } from './ui'
import { V25CaseCard } from './returns-delivery-hub'
import { DispositionPanel } from './returns-inspect'
import { EvidenceList } from './returns-evidence'
import { InspectionBadge, StateBadge, useReturnCarriers, useReturnMembers, useReturnWarehouses, useReturnsAccess, useReturnsConfig } from './returns-parts'
import { MATCH_NAME, SOURCE_NAME, channelLabel, fmtDateTime, type Claim, type ReturnCase } from './returns-model'

const money = (v: number | null) => (v == null ? '—' : fmtVnd(v))

export function CaseDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const qc = useQueryClient()
  const { canWrite, canManage, isOffice } = useReturnsAccess()
  const q = useQuery({ queryKey: ['returns', 'case', id], queryFn: () => get<ReturnCase>(`/returns/cases/${id}`) })
  const c = q.data
  const saved = (next: ReturnCase) => { qc.setQueryData(['returns', 'case', id], next); void qc.invalidateQueries({ queryKey: ['returns', 'cases'] }) }
  const reload = () => { void q.refetch() }
  const row = (label: string, value: ReactNode) => (
    <div className="flex justify-between gap-4 border-b border-ink-100 py-1 text-sm"><dt className="text-ink-500">{label}</dt><dd className="text-right font-medium">{value || '—'}</dd></div>
  )
  return (
    <div className="space-y-4">
      <Button variant="ghost" onClick={onBack}><ArrowLeft className="h-4 w-4" />Danh sách hồ sơ</Button>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={reload} />
      {c && (
        <>
          <Card title={<span>{c.number} <StateBadge c={c} /> <InspectionBadge c={c} />{c.overdue && <span className="ml-1"><Badge tone="red">Quá hạn</Badge></span>}</span>}
            actions={<Link className="text-sm font-medium text-brand-700 hover:underline" to={`/returns/inspection?case=${c.id}`}>Kiểm đếm →</Link>}>
            {c.source_inactive && <Notice tone="warning">Hồ sơ này đã ngừng dùng (nguồn được thay thế). Chỉ để tra cứu.</Notice>}
            {c.data_conflict && <div className="mb-2"><Notice tone="warning">Dữ liệu cần xác minh{c.financial_conflict ? ': số tiền giữa các dòng nguồn mâu thuẫn' : ''}{c.parcels.some((p) => p.active && p.carrier_conflict) ? ': hãng trong file khác mẫu mã vận đơn' : ''}{c.verification_status === 'source_conflict' ? ': nguồn và bằng chứng nhận không khớp' : ''}.</Notice></div>}
            <div className="grid gap-x-8 md:grid-cols-2">
              <dl>
                {row('Loại', c.workflow_label)}
                {row('Nguồn hồ sơ', SOURCE_NAME[c.source] ?? c.source)}
                {row('Sàn / gian hàng', `${channelLabel(c.order_channel)}${c.shop ? ` · ${c.shop}` : ''}`)}
                {row('Mã yêu cầu của sàn', c.external_id)}
                {row('Mã đơn hàng', c.order_number)}
                {row('Trạng thái trên sàn', [c.platform_status, c.platform_substatus].filter(Boolean).join(' / '))}
                {row('Lý do hoàn', [c.reason_label, c.reason_group_label && `nhóm: ${c.reason_group_label}`].filter(Boolean).join(' · '))}
                {row('Ngày phát sinh', fmtDate(c.return_date))}
              </dl>
              <dl>
                {row('Nghĩa vụ nhận hàng', <>{c.obligation_label}{c.obligation_verified ? ' (quản lý xác minh)' : ''}</>)}
                {row('Vận chuyển theo sàn', c.shipping_label)}
                {row('Giá trị hàng hoàn', money(c.goods_value))}
                {row('Giá trị đơn', money(c.order_amount))}
                {row('Tiền hoàn', c.refund_amount == null ? null : `${fmtVnd(c.refund_amount)}${c.refund_paid ? ' · đã hoàn' : ''}`)}
                {row('Số lượng thực nhận / cần', c.quantity_known ? `${fmtNum(c.received_qty)} / ${fmtNum(c.expected_qty)}` : `chưa đếm / ${fmtNum(c.expected_qty)}`)}
                {row('Kiện đã nhận', `${c.received_parcels} / ${c.parcel_count}`)}
                {row('Phụ trách', c.assigned_name)}
              </dl>
            </div>
          </Card>

          <Parcels c={c} canManage={canManage} onSaved={saved} onConflict={reload} />
          <Lines c={c} canManage={canManage} onSaved={saved} onConflict={reload} />
          <Card title="Hướng xử lý hàng và nhập lại kho"><DispositionPanel c={c} canWrite={canWrite && !c.source_inactive} onSaved={saved} onConflict={reload} /></Card>
          {canWrite && <Processing key={c.version} c={c} canManage={canManage} onSaved={saved} onConflict={reload} />}
          <Claims c={c} canManage={canManage} onSaved={saved} onConflict={reload} />
          <V25CaseCard id={c.id} />
          <Card title="Bằng chứng"><EvidenceList media={c.media} owner={{ case_id: c.id }} canUpload={canWrite} onUploaded={reload} /></Card>
          <Card title="Lịch sử hồ sơ">
            <ul className="divide-y divide-ink-100 text-sm">
              {c.events.map((e) => <li key={e.id} className="py-1.5"><span className="num text-ink-500">{fmtDateTime(e.at)}</span> · {e.by || 'Hệ thống'} · {e.message}</li>)}
            </ul>
            {!isOffice && <p className="mt-2 text-xs text-ink-500">Bạn thao tác trên hồ sơ được phân công hoặc kiện do bạn nhận.</p>}
          </Card>
        </>
      )}
    </div>
  )
}

interface PartProps { c: ReturnCase; canManage: boolean; onSaved: (c: ReturnCase) => void; onConflict: () => void }
const onConflictOnly = (fn: () => void) => (e: unknown) => { if (e instanceof ApiError && e.status === 409) fn() }

function Parcels({ c, canManage, onSaved, onConflict }: PartProps) {
  const carriers = useReturnCarriers()
  const [reason, setReason] = useState('')
  const [code, setCode] = useState('')
  const [edit, setEdit] = useState<{ id: string; carrier: string; exclude: boolean } | null>(null)
  const [adding, setAdding] = useState(false)
  const close = () => { setEdit(null); setAdding(false); setReason(''); setCode('') }
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => post<ReturnCase>(`/returns/cases/${c.id}/parcels`, { version: c.version, reason, ...body }),
    onSuccess: (r) => { close(); onSaved(r) }, onError: onConflictOnly(onConflict),
  })
  const current = c.parcels.find((p) => p.id === edit?.id)
  return (
    <Card title="Kiện hàng" padded={false} actions={canManage && !c.source_inactive ? <Button size="sm" variant="secondary" onClick={() => { save.reset(); setAdding(true) }}><Plus className="h-4 w-4" />Thêm mã vận đơn</Button> : undefined}>
      <div className="p-4">
        {c.parcels.length === 0 ? <Empty>Hồ sơ chưa có mã vận đơn.</Empty> : (
          <Table head={[{ label: 'Mã vận đơn' }, { label: 'Hãng' }, { label: 'Hãng trong file' }, { label: 'Nhận tại kho' }, { label: '' }]}>
            {c.parcels.map((p) => (
              <tr key={p.id} className={p.active ? '' : 'text-ink-500 line-through'}>
                <Td className="font-mono"><Copyable value={p.tracking_code} label="mã vận đơn">{p.tracking_code}</Copyable></Td>
                <Td>{p.carrier_name || '—'}{p.carrier_conflict && <span className="ml-1"><Badge tone="amber">Mâu thuẫn</Badge></span>}</Td>
                <Td>{p.source_carrier || '—'}</Td>
                <Td>{p.received_at ? `${fmtDateTime(p.received_at)} · ${p.received_by_name}` : 'Chưa nhận'}</Td>
                <Td>{canManage && !c.source_inactive && <Button size="sm" variant="ghost" onClick={() => { save.reset(); setEdit({ id: p.id, carrier: p.carrier_id ?? '', exclude: !p.active }) }}>Sửa…</Button>}</Td>
              </tr>
            ))}
          </Table>
        )}
        {c.receipts.length > 0 && (
          <p className="mt-2 text-xs text-ink-500">Sổ nhận: {c.receipts.map((r) => `${r.tracking_code || 'theo mã đơn'} (${fmtDateTime(r.received_at)}, ${r.by}${r.active ? '' : ', đã hoàn tác'}${r.match_state !== 'matched' ? `, ${MATCH_NAME[r.match_state]}` : ''})`).join('; ')}</p>
        )}
      </div>
      <Modal open={adding || !!edit} title={adding ? 'Thêm mã vận đơn' : `Sửa kiện ${current?.tracking_code ?? ''}`} onClose={close}
        footer={<><Button variant="secondary" onClick={close}>Đóng</Button><Button loading={save.isPending} disabled={reason.trim().length < 8 || (adding && !code.trim())}
          onClick={() => save.mutate(adding ? { tracking_code: code } : {
            parcel_id: edit!.id,
            // only a changed carrier is sent: sending it marks the carrier as verified by hand
            ...(edit!.carrier !== (current?.carrier_id ?? '') ? { carrier_id: edit!.carrier || null } : {}),
            ...(current && !current.received_at && edit!.exclude === current.active ? { exclude: edit!.exclude } : {}),
          })}>Lưu</Button></>}>
        <div className="space-y-3">
          {adding && <Field label="Mã vận đơn *"><input autoFocus value={code} onChange={(e) => setCode(e.target.value)} /></Field>}
          {edit && (
            <>
              <Field label="Hãng đã xác minh"><select value={edit.carrier} onChange={(e) => setEdit({ ...edit, carrier: e.target.value })}><option value="">— Chưa xác định —</option>{(carriers.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>
              {!current?.received_at && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={edit.exclude} onChange={(e) => setEdit({ ...edit, exclude: e.target.checked })} />Loại mã này khỏi hồ sơ (file sau không tự thêm lại)</label>}
            </>
          )}
          <Field label="Lý do (ít nhất 8 ký tự) *"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <ErrorBox error={save.error} />
        </div>
      </Modal>
    </Card>
  )
}

function Lines({ c, canManage, onSaved, onConflict }: PartProps) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ product_code: '', variation: '', qty_expected: 1, reason: '' })
  const save = useMutation({
    mutationFn: () => post<ReturnCase>(`/returns/cases/${c.id}/items`, { version: c.version, ...form }),
    onSuccess: (r) => { setOpen(false); setForm({ product_code: '', variation: '', qty_expected: 1, reason: '' }); onSaved(r) }, onError: onConflictOnly(onConflict),
  })
  return (
    <Card title="Hàng cần nhận" padded={false} actions={canManage && !c.source_inactive ? <Button size="sm" variant="secondary" onClick={() => { save.reset(); setOpen(true) }}><Plus className="h-4 w-4" />Thêm dòng hàng</Button> : undefined}>
      <div className="p-4">
        {c.items.length === 0 ? <Empty>Chưa có dòng hàng.</Empty> : (
          <Table head={[{ label: 'Mã' }, { label: 'Tên / phân loại' }, { label: 'Cần nhận', right: true }, { label: 'Thực nhận', right: true }, { label: 'Đơn giá', right: true }]}>
            {c.items.map((i) => (
              <tr key={i.id} className={i.active ? '' : 'text-ink-500 line-through'}>
                <Td className="font-medium">{i.product_code}</Td>
                <Td>{[i.name !== i.product_code ? i.name : '', i.variation, i.color, i.size].filter(Boolean).join(' · ') || '—'}</Td>
                <Td right>{fmtNum(i.qty_expected)}</Td>
                <Td right>{i.qty_received == null ? 'chưa đếm' : fmtNum(i.qty_received)}</Td>
                <Td right>{money(i.unit_amount)}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      <Modal open={open} title="Thêm dòng hàng" onClose={() => setOpen(false)}
        footer={<><Button variant="secondary" onClick={() => setOpen(false)}>Đóng</Button><Button loading={save.isPending} disabled={!form.product_code.trim() || form.reason.trim().length < 8} onClick={() => save.mutate()}>Thêm</Button></>}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Mã sản phẩm *"><input autoFocus value={form.product_code} onChange={(e) => setForm({ ...form, product_code: e.target.value })} /></Field>
          <Field label="Phân loại"><input value={form.variation} onChange={(e) => setForm({ ...form, variation: e.target.value })} /></Field>
          <Field label="Số lượng cần nhận *"><input type="number" min={1} value={form.qty_expected} onChange={(e) => setForm({ ...form, qty_expected: Math.max(1, Number(e.target.value) || 1) })} /></Field>
          <Field label="Lý do (ít nhất 8 ký tự) *"><input value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></Field>
          <div className="sm:col-span-2"><ErrorBox error={save.error} /></div>
        </div>
      </Modal>
    </Card>
  )
}

function Processing({ c, canManage, onSaved, onConflict }: PartProps) {
  const cfg = useReturnsConfig()
  const members = useReturnMembers(canManage)
  const warehouses = useReturnWarehouses()
  const initial = {
    processing_status: c.processing_status, assigned_to: c.assigned_to ?? '', expected_at: c.expected_at ?? '', verification_status: c.verification_status,
    verification_result: c.verification_result, no_physical_return: c.no_physical_return, obligation_override: '', reason_id: c.reason_id ? String(c.reason_id) : '',
    warehouse_id: c.warehouse_id ? String(c.warehouse_id) : '',
  }
  const [form, setForm] = useState(initial)
  const [note, setNote] = useState('')
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = { version: c.version, note }
      for (const key of Object.keys(initial) as (keyof typeof initial)[]) {
        if (form[key] === initial[key]) continue
        const v = form[key]
        body[key] = key === 'reason_id' || key === 'warehouse_id' ? (v ? Number(v) : null) : key === 'assigned_to' || key === 'expected_at' ? v || null : v
      }
      return put<ReturnCase>(`/returns/cases/${c.id}`, body)
    },
    onSuccess: (r) => { setNote(''); onSaved(r) }, onError: onConflictOnly(onConflict),
  })
  const set = <K extends keyof typeof initial>(key: K, value: (typeof initial)[K]) => setForm((f) => ({ ...f, [key]: value }))
  return (
    <Card title={canManage ? 'Xử lý nội bộ' : 'Ghi chú xử lý'}>
      <div className="space-y-3">
        {canManage && (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="Trạng thái xử lý"><select value={form.processing_status} onChange={(e) => set('processing_status', e.target.value)}>{(cfg.data?.processing ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></Field>
            <Field label="Người phụ trách"><select value={form.assigned_to} onChange={(e) => set('assigned_to', e.target.value)}><option value="">— Chưa phân công —</option>{(members.data ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>
            <Field label="Ngày dự kiến hàng về" hint="Quá hạn chỉ tính theo ngày này."><input type="date" value={form.expected_at} onChange={(e) => set('expected_at', e.target.value)} /></Field>
            <Field label="Tình trạng tra soát"><select value={form.verification_status} onChange={(e) => set('verification_status', e.target.value)}>
              {!cfg.data?.verification.some((o) => o.value === form.verification_status) && <option value={form.verification_status}>Cần xác minh nguồn</option>}
              {(cfg.data?.verification ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></Field>
            <Field label="Kết quả xác minh của ĐVVC" className="sm:col-span-2"><input value={form.verification_result} onChange={(e) => set('verification_result', e.target.value)} /></Field>
            <Field label="Xác minh nghĩa vụ nhận hàng"><select value={form.obligation_override} onChange={(e) => set('obligation_override', e.target.value)}><option value="">— Giữ nguyên —</option><option value="source">Theo file nguồn</option><option value="required">Cần nhận hàng</option><option value="not_required">Không cần nhận</option></select></Field>
            <Field label="Lý do hoàn (phân loại)"><select value={form.reason_id} onChange={(e) => set('reason_id', e.target.value)}><option value="">— Theo nguồn —</option>{(cfg.data?.reasons ?? []).filter((r) => r.active || String(r.id) === form.reason_id).map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select></Field>
            <Field label="Kho nhận" hint={c.has_receipt ? 'Đã nhận kiện: không đổi được.' : undefined}><select value={form.warehouse_id} disabled={c.has_receipt} onChange={(e) => set('warehouse_id', e.target.value)}><option value="">— Chưa xác định —</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></Field>
            <label className="flex items-center gap-2 text-sm sm:col-span-3"><input type="checkbox" checked={form.no_physical_return} disabled={c.has_receipt} onChange={(e) => set('no_physical_return', e.target.checked)} />Xác nhận không yêu cầu trả hàng vật lý</label>
          </div>
        )}
        <Field label="Ghi chú cho thay đổi này (ít nhất 8 ký tự) *"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <ErrorBox error={save.error} />
        <Button loading={save.isPending} disabled={note.trim().length < 8} onClick={() => save.mutate()}>Lưu vào hồ sơ</Button>
        {canManage && <p className="text-xs text-ink-500">Quản lý được chuyển trạng thái tự do, trừ: “Đã được bồi hoàn” cần số tiền và ngày thực nhận ở khiếu nại; “Hoàn thành” cần không còn khiếu nại mở và đã kiểm đủ mới nhất (hoặc xác nhận không cần trả hàng).</p>}
      </div>
    </Card>
  )
}

type ClaimForm = {
  id: string; status: string; reason: string; claim_type: string; responsible_party: string; carrier_name: string; parcel_id: string; assigned_to: string
  deadline: string; requested: string; approved: string; received: string; received_on: string
}
const blankClaim = (c: ReturnCase): ClaimForm => ({
  id: '', status: 'open', reason: '', claim_type: 'other', responsible_party: 'carrier', carrier_name: c.carrier, parcel_id: '', assigned_to: '', deadline: '',
  requested: '', approved: '', received: '', received_on: '',
})
const fromClaim = (x: Claim): ClaimForm => ({
  id: x.id, status: x.status, reason: x.reason, claim_type: x.claim_type, responsible_party: x.responsible_party, carrier_name: x.carrier_name,
  parcel_id: x.parcel_id ?? '', assigned_to: x.assigned_to ?? '', deadline: x.deadline ?? '', requested: x.requested?.toString() ?? '',
  approved: x.approved?.toString() ?? '', received: x.received?.toString() ?? '', received_on: x.received_on ?? '',
})

function Claims({ c, canManage, onSaved, onConflict }: PartProps) {
  const cfg = useReturnsConfig()
  const members = useReturnMembers(canManage)
  const [form, setForm] = useState<ClaimForm | null>(null)
  const amount = (v: string) => (v.trim() === '' ? null : Number(v.replace(/[.,\s]/g, '')))
  const save = useMutation({
    mutationFn: (f: ClaimForm) => {
      const body = {
        version: c.version, status: f.status, reason: f.reason, claim_type: f.claim_type, responsible_party: f.responsible_party, carrier_name: f.carrier_name,
        parcel_id: f.parcel_id || null, assigned_to: f.assigned_to || null, deadline: f.deadline || null, requested: amount(f.requested),
        approved: amount(f.approved), received: amount(f.received), received_on: f.received_on || null,
      }
      return f.id ? put<ReturnCase>(`/returns/cases/${c.id}/claims/${f.id}`, body) : post<ReturnCase>(`/returns/cases/${c.id}/claims`, body)
    },
    onSuccess: (r) => { setForm(null); onSaved(r) }, onError: onConflictOnly(onConflict),
  })
  const set = (patch: Partial<ClaimForm>) => setForm((f) => (f ? { ...f, ...patch } : f))
  return (
    <Card title={`Khiếu nại (${c.claim_list.length})`} padded={false} actions={canManage ? <Button size="sm" variant="secondary" onClick={() => { save.reset(); setForm(blankClaim(c)) }}><Plus className="h-4 w-4" />Tạo khiếu nại</Button> : undefined}>
      <div className="p-4">
        {c.claim_list.length === 0 ? <Empty>Chưa có khiếu nại.</Empty> : (
          <Table head={[{ label: 'Trạng thái' }, { label: 'Bên chịu trách nhiệm' }, { label: 'Lý do' }, { label: 'Hạn' }, { label: 'Yêu cầu', right: true }, { label: 'Chấp nhận', right: true }, { label: 'Thực nhận', right: true }, { label: '' }]}>
            {c.claim_list.map((x) => (
              <tr key={x.id}>
                <Td><Badge tone={x.status === 'paid' ? 'green' : x.status === 'lost' ? 'red' : x.status === 'closed' ? 'gray' : 'amber'}>{x.status_label}</Badge></Td>
                <Td>{cfg.data?.parties.find((p) => p.value === x.responsible_party)?.label ?? x.responsible_party}<div className="text-xs text-ink-500">{x.carrier_name}{x.assigned_name ? ` · ${x.assigned_name}` : ''}</div></Td>
                <Td className="max-w-[18rem] text-xs">{x.reason}</Td>
                <Td className="whitespace-nowrap">{x.deadline ? fmtDate(x.deadline) : '—'}</Td>
                <Td right>{money(x.requested)}</Td><Td right>{money(x.approved)}</Td>
                <Td right>{money(x.received)}{x.received_on && <div className="text-xs text-ink-500">{fmtDate(x.received_on)}</div>}</Td>
                <Td>{canManage && <Button size="sm" variant="ghost" onClick={() => { save.reset(); setForm(fromClaim(x)) }}>Sửa…</Button>}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      <Modal open={!!form} wide title={form?.id ? 'Cập nhật khiếu nại' : 'Tạo khiếu nại'} onClose={() => setForm(null)}
        footer={<><Button variant="secondary" onClick={() => setForm(null)}>Đóng</Button><Button loading={save.isPending} disabled={!form || form.reason.trim().length < 8} onClick={() => form && save.mutate(form)}>Lưu khiếu nại</Button></>}>
        {form && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Trạng thái"><select value={form.status} onChange={(e) => set({ status: e.target.value })}>{(cfg.data?.claim_statuses ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></Field>
            <Field label="Bên chịu trách nhiệm"><select value={form.responsible_party} onChange={(e) => set({ responsible_party: e.target.value })}>{(cfg.data?.parties ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></Field>
            <Field label="Tên hãng / đơn vị"><input value={form.carrier_name} onChange={(e) => set({ carrier_name: e.target.value })} /></Field>
            <Field label="Kiện liên quan"><select value={form.parcel_id} onChange={(e) => set({ parcel_id: e.target.value })}><option value="">Cả hồ sơ</option>{c.parcels.map((p) => <option key={p.id} value={p.id}>{p.tracking_code}</option>)}</select></Field>
            <Field label="Người theo dõi"><select value={form.assigned_to} onChange={(e) => set({ assigned_to: e.target.value })}><option value="">— Chưa phân công —</option>{(members.data ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>
            <Field label="Hạn xử lý"><input type="date" value={form.deadline} onChange={(e) => set({ deadline: e.target.value })} /></Field>
            <Field label="Số tiền yêu cầu (đ)"><input inputMode="numeric" value={form.requested} onChange={(e) => set({ requested: e.target.value })} /></Field>
            <Field label="Số tiền được chấp nhận (đ)"><input inputMode="numeric" value={form.approved} onChange={(e) => set({ approved: e.target.value })} /></Field>
            <Field label="Số tiền thực nhận (đ)" hint="Cần kèm ngày thực nhận."><input inputMode="numeric" value={form.received} onChange={(e) => set({ received: e.target.value })} /></Field>
            <Field label="Ngày thực nhận"><input type="date" value={form.received_on} onChange={(e) => set({ received_on: e.target.value })} /></Field>
            <Field label="Lý do khiếu nại (ít nhất 8 ký tự) *" className="sm:col-span-2"><textarea rows={3} value={form.reason} onChange={(e) => set({ reason: e.target.value })} /></Field>
            <div className="sm:col-span-2"><ErrorBox error={save.error} /></div>
          </div>
        )}
      </Modal>
    </Card>
  )
}
