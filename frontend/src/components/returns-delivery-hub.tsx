// "Giao hoàn & phát lại" (rules of the team's V25 app): where each return parcel is with the carrier, who to call,
// when to follow up, and whether a cancelled / failed order was finally delivered to the customer.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Building2, CheckCircle2, Clock, Phone, Plus, Truck } from 'lucide-react'
import { useState } from 'react'
import { get, post, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { channelLabel, fmtDateTime } from './returns-model'
import { useReturnsAccess } from './returns-parts'
import type { V25Case, V25Contact, V25Detail, V25List } from './returns-v25-model'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Pagination, Spinner, Table, Td } from './ui'

const STATUS_TONE: Record<string, 'gray' | 'blue' | 'amber' | 'red' | 'green' | 'brand'> = {
  'Chưa xác minh': 'gray', 'Đang giao hoàn': 'blue', 'Cần xác minh kho vận': 'amber', 'Sàn báo đã trả nhưng ĐVVC chưa trả': 'red', 'Đã xác minh chưa nhận': 'amber',
  'Đang đòi đơn': 'amber', 'Hẹn giao lại': 'blue', 'Đang khiếu nại': 'red', 'Phát lại hàng thành công': 'green', 'Đã bồi thường': 'green', 'Đã đóng đối soát': 'gray', 'Đã nhận tại kho': 'green',
}
const toLocal = (iso: string | null | undefined) => (iso ? iso.slice(0, 16) : '')
const fromLocal = (v: string) => (v ? `${v}:00+07:00` : null)

export function DeliveryHub() {
  const [status, setStatus] = useState('')
  const [carrier, setCarrier] = useState('')
  const [followup, setFollowup] = useState('')
  const [stage, setStage] = useState('')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [open, setOpen] = useState<string | null>(null)
  const query = { delivery_status: status || undefined, carrier: carrier || undefined, followup: followup || undefined, stage: stage || undefined, q: q.trim() || undefined, page, page_size: 50 }
  const list = useQuery({ queryKey: ['returns', 'v25-cases', query], queryFn: () => get<V25List>('/returns/v25/cases', query), placeholderData: (p) => p })
  const overview = useQuery({ queryKey: ['returns', 'v25-overview'], queryFn: () => get<Record<string, number | object>>('/returns/v25/overview') })
  const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(1) }
  const d = list.data
  const num = (k: string) => Number(overview.data?.[k] ?? 0)
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {[['Sàn báo trả · kho chưa nhận', d?.metrics.mismatch ?? 0, AlertTriangle, 'text-amber-600'], ['Cần theo dõi / đòi đơn', d?.metrics.followup ?? 0, Truck, 'text-brand-600'],
          ['Đến hẹn liên hệ', num('followups_due_today') + num('followups_overdue'), Clock, 'text-sky-700'], ['Chưa rõ người / bưu cục', d?.metrics.unassigned ?? 0, Building2, 'text-ink-500'],
          ['Phát lại hàng thành công', d?.metrics.redelivered ?? 0, CheckCircle2, 'text-emerald-600']].map(([k, v, Icon, tone]) => {
          const I = Icon as typeof Truck
          return <div key={String(k)} className="rounded-xl border border-ink-100 bg-white p-4"><div className="text-[11px] font-semibold uppercase tracking-wide text-ink-500">{String(k)}</div><div className="mt-2 flex items-end justify-between"><span className="num text-3xl font-bold text-ink-900">{fmtNum(Number(v))}</span><I className={`h-5 w-5 ${tone as string}`} aria-hidden /></div></div>
        })}
      </div>
      <Card>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Field label="Tìm mã vận đơn, mã đơn, hồ sơ"><input type="search" value={q} onChange={(e) => reset(setQ)(e.target.value)} /></Field>
          <Field label="Trạng thái giao hoàn"><select value={status} onChange={(e) => reset(setStatus)(e.target.value)}><option value="">Tất cả</option>{(d?.statuses ?? []).map((s) => <option key={s} value={s}>{s} ({fmtNum(d?.counts[s] ?? 0)})</option>)}</select></Field>
          <Field label="Đơn vị vận chuyển"><select value={carrier} onChange={(e) => reset(setCarrier)(e.target.value)}><option value="">Tất cả</option>{(d?.carriers ?? []).map((c) => <option key={c}>{c}</option>)}</select></Field>
          <Field label="Hẹn theo dõi"><select value={followup} onChange={(e) => reset(setFollowup)(e.target.value)}><option value="">Tất cả</option><option value="due">Đến hạn hôm nay</option><option value="overdue">Quá hẹn</option><option value="needed">Cần đặt hẹn</option><option value="none">Chưa đặt hẹn</option></select></Field>
          <Field label="Giai đoạn kho"><select value={stage} onChange={(e) => reset(setStage)(e.target.value)}><option value="">Tất cả</option>{(d?.stages ?? []).map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</select></Field>
        </div>
      </Card>
      <ErrorBox error={list.error} />
      {list.isLoading && <Spinner />}
      {d && (
        <Card padded={false} title={`${fmtNum(d.total)} hồ sơ`}>
          {!d.items.length ? <div className="p-4"><Empty>Không có hồ sơ phù hợp bộ lọc.</Empty></div> : (
            <>
              <Table head={[{ label: 'Hồ sơ' }, { label: 'Đơn · vận đơn' }, { label: 'ĐVVC · người giao' }, { label: 'Kho' }, { label: 'Trạng thái giao hoàn' }, { label: 'Hẹn theo dõi' }]}>
                {d.items.map((c) => <HubRow key={c.id} c={c} onOpen={() => setOpen(c.id)} />)}
              </Table>
              <Pagination page={page} pageSize={50} total={d.total} onPage={setPage} unit="hồ sơ" busy={list.isFetching} />
            </>
          )}
        </Card>
      )}
      {open && <DeliveryDialog id={open} onClose={() => setOpen(null)} />}
    </div>
  )
}

function HubRow({ c, onOpen }: { c: V25Case; onOpen: () => void }) {
  const del = c.extras.delivery
  return (
    <tr>
      <Td><button type="button" className="whitespace-nowrap font-semibold text-brand-700 underline" onClick={onOpen}>{c.number}</button><div className="text-xs text-ink-500">{channelLabel(c.order_channel)} · {c.workflow_label}</div></Td>
      <Td className="text-xs"><div className="break-all">{c.order_number}</div><div className="break-all text-ink-500">{c.tracking_codes.join(', ') || 'Chưa có mã vận đơn'}</div></Td>
      <Td className="text-xs">{del.carrier || c.carrier || '—'}{del.courier_name && <div className="text-ink-500">{del.courier_name}{del.courier_phone && ` · ${del.courier_phone}`}</div>}</Td>
      <Td><Badge tone={c.hub.received ? 'green' : 'gray'}>{c.hub.stage_label}</Badge>{c.hub.mismatch && <div><Badge tone="amber">Lệch trạng thái</Badge></div>}</Td>
      <Td><Badge tone={STATUS_TONE[del.status] ?? 'gray'}>{del.status || 'Chưa xác minh'}</Badge>{c.extras.redelivery.confirmed && <div className="text-xs text-emerald-700">Đã phát lại cho khách</div>}</Td>
      <Td className="whitespace-nowrap text-xs">{del.followup_at ? fmtDateTime(del.followup_at) : '—'}{c.hub.overdue && <div><Badge tone="red">Quá hẹn</Badge></div>}{c.hub.due_today && !c.hub.overdue && <div><Badge tone="amber">Hôm nay</Badge></div>}</Td>
    </tr>
  )
}

function DeliveryDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const qc = useQueryClient()
  const { canWrite } = useReturnsAccess()
  const q = useQuery({ queryKey: ['returns', 'v25-case', id], queryFn: () => get<V25Detail>(`/returns/v25/cases/${id}`) })
  const contacts = useQuery({ queryKey: ['returns', 'v25-contacts', 'active'], queryFn: () => get<V25Contact[]>('/returns/v25/contacts', { active: true }) })
  const done = () => { void qc.invalidateQueries({ queryKey: ['returns'] }) }
  const c = q.data
  return (
    <Modal open wide title={c ? `${c.number} · giao hoàn` : 'Giao hoàn'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} />
      {c && <Body key={`${c.id}-${c.extras.delivery.revision}-${c.extras.redelivery.confirmed}`} c={c} contacts={contacts.data ?? []} canWrite={canWrite} onSaved={done} />}
    </Modal>
  )
}

function Body({ c, contacts, canWrite, onSaved }: { c: V25Detail; contacts: V25Contact[]; canWrite: boolean; onSaved: () => void }) {
  const del = c.extras.delivery
  const [f, setF] = useState({ status: del.status || 'Chưa xác minh', contact_id: del.contact_id || '', carrier: del.carrier || c.carrier || '', courier_name: del.courier_name ?? '', courier_phone: del.courier_phone ?? '',
    branch_name: del.branch_name ?? '', branch_phone: del.branch_phone ?? '', followup_at: toLocal(del.followup_at), claim_no: del.claim_no, evidence_url: del.evidence_url, note: del.note })
  const [note, setNote] = useState('')
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }))
  const pick = (cid: string) => {
    const ct = contacts.find((x) => x.contact_id === cid)
    setF((x) => ({ ...x, contact_id: cid, ...(ct ? { carrier: ct.carrier, courier_name: ct.courier_name ?? '', courier_phone: ct.courier_phone ?? '', branch_name: ct.branch_name, branch_phone: ct.branch_phone ?? '' } : {}) }))
  }
  const save = useMutation({ meta: { success: 'Đã lưu thông tin giao hoàn.' },
    mutationFn: () => put(`/returns/v25/cases/${c.id}/delivery`, { revision: del.revision, ...f, contact_id: f.contact_id, followup_at: fromLocal(f.followup_at) }),
    onSuccess: onSaved })
  const redeliver = useMutation({ meta: { success: 'Đã cập nhật phát lại cho khách.' },
    mutationFn: (action: 'confirm' | 'reopen') => post(`/returns/v25/cases/${c.id}/redelivery`, { action, note: note.trim(), delivered_at: action === 'confirm' ? new Date().toISOString() : undefined }),
    onSuccess: onSaved })
  const options = c.hub.status_options.length ? c.hub.status_options : [f.status]
  const off = !canWrite
  return (
    <div className="space-y-4 text-sm">
      <p>{channelLabel(c.order_channel)} · đơn <b className="break-all">{c.order_number}</b> · {c.state_label ?? c.case.state_label} · {c.hub.stage_label}{c.extras.customer_name && <> · khách <b>{c.extras.customer_name}</b></>}{c.extras.personal_masked && <span className="text-ink-500"> · thông tin khách bị ẩn theo vai trò</span>}</p>
      {c.hub.mismatch && <Notice tone="warning">Trạng thái giao hoàn đang lệch với việc kho đã nhận hay chưa. Hãy kiểm tra lại với đơn vị vận chuyển.</Notice>}
      <fieldset disabled={off} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Trạng thái giao hoàn"><select value={f.status} onChange={(e) => set('status', e.target.value)}>{options.map((s) => <option key={s}>{s}</option>)}</select></Field>
          <Field label="Chọn từ danh bạ"><select value={f.contact_id} onChange={(e) => pick(e.target.value)}><option value="">Nhập tay</option>{contacts.map((x) => <option key={x.contact_id} value={x.contact_id}>{x.carrier} · {x.branch_name || x.courier_name || 'không tên'}</option>)}</select></Field>
          <Field label="Hẹn theo dõi"><input type="datetime-local" value={f.followup_at} onChange={(e) => set('followup_at', e.target.value)} /></Field>
          <Field label="Đơn vị vận chuyển"><input value={f.carrier} onChange={(e) => set('carrier', e.target.value)} /></Field>
          <Field label="Nhân viên giao hoàn"><input value={f.courier_name} onChange={(e) => set('courier_name', e.target.value)} /></Field>
          <Field label="SĐT nhân viên"><input inputMode="tel" value={f.courier_phone} onChange={(e) => set('courier_phone', e.target.value)} /></Field>
          <Field label="Bưu cục"><input value={f.branch_name} onChange={(e) => set('branch_name', e.target.value)} /></Field>
          <Field label="SĐT bưu cục"><input inputMode="tel" value={f.branch_phone} onChange={(e) => set('branch_phone', e.target.value)} /></Field>
          <Field label="Số khiếu nại"><input value={f.claim_no} onChange={(e) => set('claim_no', e.target.value)} /></Field>
          <Field label="Link bằng chứng (https)" className="sm:col-span-2"><input type="url" value={f.evidence_url} placeholder="https://" onChange={(e) => set('evidence_url', e.target.value)} /></Field>
          <Field label="Ghi chú"><input value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        </div>
        {canWrite && <Button type="button" loading={save.isPending} onClick={() => save.mutate()}><Phone className="h-4 w-4" />Lưu giao hoàn</Button>}
        <ErrorBox error={save.error} />
      </fieldset>

      {(c.hub.can_redeliver || c.extras.redelivery.confirmed) && (
        <section className="space-y-2 rounded-lg border border-ink-100 p-3">
          <h4 className="font-semibold">Phát lại thành công cho khách</h4>
          {c.extras.redelivery.confirmed
            ? <p>Đã xác nhận {c.extras.redelivery.confirmed_at ? fmtDateTime(c.extras.redelivery.confirmed_at) : ''} · {c.extras.redelivery.source || 'thủ công'}.</p>
            : <p className="text-ink-500">Chỉ dùng cho đơn hủy / giao thất bại chưa từng nhập kho mà shipper đã giao lại thành công cho khách.</p>}
          {canWrite && (
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Ghi chú xác minh" className="min-w-[14rem] flex-1"><input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
              {c.extras.redelivery.confirmed
                ? <Button type="button" variant="secondary" loading={redeliver.isPending} disabled={note.trim().length < 3} onClick={() => redeliver.mutate('reopen')}>Mở lại (chưa giao được)</Button>
                : <Button type="button" loading={redeliver.isPending} disabled={note.trim().length < 3} onClick={() => redeliver.mutate('confirm')}>Xác nhận đã phát lại</Button>}
            </div>
          )}
          <ErrorBox error={redeliver.error} />
        </section>
      )}

      {c.refund.applicable && <RefundSection c={c} canWrite={canWrite} onSaved={onSaved} />}

      <section>
        <h4 className="mb-1 font-semibold">Lịch sử đối soát</h4>
        {!c.audit.length ? <p className="text-ink-500">Chưa có thao tác.</p> : (
          <ol className="max-h-48 space-y-1 overflow-y-auto">{c.audit.map((a) => <li key={a.id} className="rounded-lg border border-ink-100 px-3 py-1.5"><b>{a.action}</b> <span className="text-ink-500">· {a.performed_by_name.replace(/\s*\(ou_[^)]*\)/, '')} · {a.performed_at ? fmtDateTime(a.performed_at) : ''}</span></li>)}</ol>
        )}
      </section>
    </div>
  )
}

const GROUPS: [string, string][] = [['source', 'Theo file của sàn'], ['refund_only', 'Chỉ hoàn tiền thường'], ['sample', 'Hàng mẫu đủ điều kiện hoàn tiền']]
const REASONS: [string, string][] = [['', 'Không chọn'], ['missing_items', 'Thiếu hàng'], ['wrong_items', 'Sai hàng'], ['other', 'Lý do khác']]
const CHECKS: [string, string][] = [['', 'Chưa phân loại'], ['platform_rejected', 'Đã check: sàn từ chối'], ['platform_approved', 'Đã check: sàn duyệt'], ['pending_review', 'Chờ kiểm tra lại']]

function RefundSection({ c, canWrite, onSaved }: { c: V25Detail; canWrite: boolean; onSaved: () => void }) {
  const r = c.refund
  const [group, setGroup] = useState(r.manual.group || 'source')
  const [reason, setReason] = useState(r.manual.reason_code || '')
  const [custom, setCustom] = useState(r.manual.reason_code === 'other' ? r.manual.reason_text : '')
  const [check, setCheck] = useState(r.check.code || '')
  const save = useMutation({ meta: { success: 'Đã lưu phân loại chỉ hoàn tiền.' },
    mutationFn: () => put(`/returns/v25/cases/${c.id}/refund-classification`, {
      revision: r.revision, operation_id: crypto.randomUUID(), group, ...(reason ? { manual_reason: reason } : {}), ...(reason === 'other' ? { custom_reason: custom.trim() } : {}), ...(check ? { check_status: check } : {}),
    }),
    onSuccess: onSaved })
  return (
    <section className="space-y-2 rounded-lg border border-ink-100 p-3">
      <h4 className="font-semibold">Phân loại chỉ hoàn tiền</h4>
      <p className="text-ink-500">Hiện tại: <b>{r.kind_label}</b> · lý do hiệu lực: {r.effective_reason || '—'}</p>
      <fieldset disabled={!canWrite} className="grid gap-3 sm:grid-cols-3">
        <Field label="Nhóm"><select value={group} onChange={(e) => setGroup(e.target.value)}>{GROUPS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        <Field label="Lý do (khi chỉ hoàn tiền thường)"><select value={reason} onChange={(e) => setReason(e.target.value)}>{REASONS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        {reason === 'other' && <Field label="Lý do khác (≥ 3 ký tự)"><input value={custom} onChange={(e) => setCustom(e.target.value)} /></Field>}
        <Field label="Kiểm tra đơn"><select value={check} onChange={(e) => setCheck(e.target.value)}>{CHECKS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
      </fieldset>
      {canWrite && <Button type="button" size="sm" loading={save.isPending} onClick={() => save.mutate()}>Lưu phân loại</Button>}
      <ErrorBox error={save.error} />
    </section>
  )
}

// ---------------------------------------------------------------- shipper / branch phone book

export function ContactsPanel() {
  const qc = useQueryClient()
  const { canWrite } = useReturnsAccess()
  const [onlyActive, setOnlyActive] = useState(true)
  const [editing, setEditing] = useState<V25Contact | 'new' | null>(null)
  const q = useQuery({ queryKey: ['returns', 'v25-contacts', onlyActive], queryFn: () => get<V25Contact[]>('/returns/v25/contacts', { active: onlyActive || undefined }) })
  return (
    <Card padded={false} title="Danh bạ shipper và bưu cục" description="Chọn nhanh khi cập nhật giao hoàn. Khóa liên hệ gồm hãng, nhân viên, bưu cục và số điện thoại."
      actions={<>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={onlyActive} onChange={(e) => setOnlyActive(e.target.checked)} />Đang dùng</label>
        {canWrite && <Button size="sm" onClick={() => setEditing('new')}><Plus className="h-4 w-4" />Thêm liên hệ</Button>}
      </>}>
      <ErrorBox error={q.error} />
      {q.isLoading && <Spinner />}
      {q.data && (!q.data.length ? <div className="p-4"><Empty>Chưa có liên hệ nào.</Empty></div> : (
        <Table head={[{ label: 'Hãng' }, { label: 'Nhân viên' }, { label: 'SĐT nhân viên' }, { label: 'Bưu cục' }, { label: 'SĐT bưu cục' }, { label: 'Trạng thái' }, { label: '' }]}>
          {q.data.map((x) => (
            <tr key={x.contact_id}><Td>{x.carrier}</Td><Td>{x.courier_name || '—'}</Td><Td>{x.courier_phone || '—'}</Td><Td>{x.branch_name || '—'}</Td><Td>{x.branch_phone || '—'}</Td>
              <Td>{x.active ? <Badge tone="green">Đang dùng</Badge> : <Badge tone="gray">Ngừng</Badge>}</Td><Td right>{canWrite && <Button size="sm" variant="ghost" onClick={() => setEditing(x)}>Sửa</Button>}</Td></tr>
          ))}
        </Table>
      ))}
      {editing && <ContactDialog value={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); void qc.invalidateQueries({ queryKey: ['returns'] }) }} />}
    </Card>
  )
}

function ContactDialog({ value, onClose, onSaved }: { value: V25Contact | null; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ carrier: value?.carrier ?? '', courier_name: value?.courier_name ?? '', courier_phone: value?.courier_phone ?? '', branch_name: value?.branch_name ?? '', branch_phone: value?.branch_phone ?? '', contact_note: value?.contact_note ?? '', active: value?.active ?? true })
  const save = useMutation({ meta: { success: 'Đã lưu liên hệ.' },
    mutationFn: () => (value ? put(`/returns/v25/contacts/${value.contact_id}`, { revision: value.revision, ...f }) : post('/returns/v25/contacts', f)), onSuccess: onSaved })
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }))
  return (
    <Modal open title={value ? 'Sửa liên hệ' : 'Thêm liên hệ'} onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} disabled={!f.carrier.trim()} onClick={() => save.mutate()}>Lưu</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Hãng" required><input value={f.carrier} onChange={(e) => set('carrier', e.target.value)} /></Field>
        <Field label="Nhân viên giao hoàn"><input value={f.courier_name} onChange={(e) => set('courier_name', e.target.value)} /></Field>
        <Field label="SĐT nhân viên"><input value={f.courier_phone} onChange={(e) => set('courier_phone', e.target.value)} /></Field>
        <Field label="Bưu cục"><input value={f.branch_name} onChange={(e) => set('branch_name', e.target.value)} /></Field>
        <Field label="SĐT bưu cục"><input value={f.branch_phone} onChange={(e) => set('branch_phone', e.target.value)} /></Field>
        <Field label="Ghi chú"><input value={f.contact_note} onChange={(e) => set('contact_note', e.target.value)} /></Field>
      </div>
      <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={f.active} onChange={(e) => setF({ ...f, active: e.target.checked })} />Đang dùng</label>
      <div className="mt-2"><ErrorBox error={save.error} /></div>
    </Modal>
  )
}

/** A compact card for the case page: customer (masked by role), delivery status, refund classification, with a button to edit them. */
export function V25CaseCard({ id }: { id: string }) {
  const [open, setOpen] = useState(false)
  const q = useQuery({ queryKey: ['returns', 'v25-case', id], queryFn: () => get<V25Detail>(`/returns/v25/cases/${id}`), retry: false })
  const c = q.data
  if (!c) return null
  const x = c.extras
  const rows: [string, string | null][] = [
    ['Giao hoàn', x.delivery.status || 'Chưa xác minh'], ['ĐVVC · người giao', [x.delivery.carrier, x.delivery.courier_name, x.delivery.courier_phone].filter(Boolean).join(' · ') || null],
    ['Hẹn theo dõi', x.delivery.followup_at ? fmtDateTime(x.delivery.followup_at) : null], ['Phát lại cho khách', x.redelivery.confirmed ? `Đã xác nhận ${x.redelivery.confirmed_at ? fmtDateTime(x.redelivery.confirmed_at) : ''}` : null],
    ['Phân loại hoàn tiền', c.refund.applicable ? `${c.refund.kind_label} · ${c.refund.check.label}` : null], ['Ngày tính báo cáo', `${c.report_date.label}: ${c.report_date.day}${c.report_date.fallback ? ' (dự phòng)' : ''}`],
    ['Khách', x.personal_masked ? 'Ẩn theo vai trò' : [x.customer_name, x.buyer_username].filter(Boolean).join(' · ') || null],
  ]
  return (
    <>
      <Card title="Giao hoàn và thông tin từ app V25" actions={<Button size="sm" variant="secondary" onClick={() => setOpen(true)}>Mở đối soát giao hoàn</Button>}>
        <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
          {rows.filter(([, v]) => v).map(([k, v]) => <div key={k} className="flex gap-2"><dt className="w-40 shrink-0 text-ink-500">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}
        </dl>
      </Card>
      {open && <DeliveryDialog id={id} onClose={() => setOpen(false)} />}
    </>
  )
}
