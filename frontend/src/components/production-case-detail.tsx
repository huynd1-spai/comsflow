// One defect case: balances, evidence, the action ledger and the next actions allowed for the signed-in person.
// "Receive the repaired units" and "receive new replacement goods" are deliberately two different actions.
import { useMutation, useQuery } from '@tanstack/react-query'
import { PackageCheck, PackagePlus } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { today, usePermissions } from './production-parts'
import { QcBatchModal } from './production-qc-batch'
import { Files, PickFiles, filesForm, sendForm, useCapabilities, useKeyedPost, useRefresh } from './production-quality-parts'
import { ACTION_LABEL, BATCH_STATE, CASE_STATUS, type BatchDetail, type CaseDetail } from './production-quality-model'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Spinner } from './ui'

type Need = 'qty' | 'plan' | 'location' | 'due' | 'document' | 'reason' | 'files' | 'assignee' | 'bucket' | 'executor'
const EXECUTOR_LABEL: Record<string, string> = { send_repair: 'Xưởng nhận sửa', return_goods: 'Xưởng nhận hàng trả', scrap: 'Đơn vị thực hiện loại bỏ' }
interface Spec { caps: string[]; fields: Need[]; when: (c: CaseDetail) => boolean; hint: string }
const waiting = (c: CaseDetail) => c.replacement_approved - c.replacement_delivered
const SPECS: Record<string, Spec> = {
  propose_plan: { caps: ['qc_record', 'defect_handle', 'order_edit'], fields: ['plan', 'reason'], when: (c) => c.status !== 'CLOSED' && c.open > 0, hint: 'Chỉ là đề xuất, chưa đổi gì.' },
  approve_plan: { caps: ['defect_approve'], fields: ['plan', 'location', 'assignee', 'due', 'reason'], when: (c) => c.status !== 'CLOSED' && c.open > 0, hint: 'Duyệt phương án. Chọn "Sửa" cho hàng đang loại chờ quyết định sẽ chuyển chúng sang chờ sửa.' },
  assign: { caps: ['defect_handle', 'defect_approve'], fields: ['location', 'assignee', 'due'], when: (c) => c.status !== 'CLOSED', hint: 'Cập nhật vị trí hàng, người xử lý, hạn.' },
  send_repair: { caps: ['defect_handle'], fields: ['qty', 'executor', 'location', 'due', 'document'], when: (c) => c.plan === 'REPAIR' && c.held > 0, hint: 'Chuyển hàng chờ sửa tại kho sang xưởng.' },
  rework_return: { caps: ['defect_handle'], fields: ['qty', 'document'], when: (c) => c.workshop > 0, hint: 'Chính các sản phẩm đã gửi sửa quay về: KHÔNG tăng số nhận mới; chuyển sang chờ tái QC.' },
  return_goods: { caps: ['defect_handle'], fields: ['qty', 'executor', 'document', 'reason'], when: (c) => c.plan === 'RETURN' && c.held + c.rejected_pending > 0, hint: 'Hoàn trả hẳn cho xưởng.' },
  scrap: { caps: ['defect_approve'], fields: ['qty', 'executor', 'reason', 'files'], when: (c) => c.plan === 'SCRAP' && c.held + c.rejected_pending > 0, hint: 'Loại bỏ, bắt buộc có biên bản / ảnh.' },
  accept_loss: { caps: ['defect_approve'], fields: ['qty', 'reason', 'files'], when: (c) => !!c.plan && c.workshop > 0, hint: 'Duyệt chấp nhận mất / thiếu phần còn ở xưởng.' },
  split: { caps: ['defect_approve'], fields: ['qty', 'bucket', 'reason'], when: (c) => c.status !== 'CLOSED' && c.held + c.rejected_pending > 0 && c.open > 1, hint: 'Tách một phần sang case con khi đổi phương án; tổng lượng giữ nguyên.' },
  approve_replacement: { caps: ['defect_approve'], fields: ['qty', 'due', 'reason'], when: (c) => c.status !== 'CLOSED' && c.rejected + c.rejected_pending - c.replacement_approved > 0, hint: 'Cho phép xưởng giao hàng MỚI thay cho hàng loại / hoàn trả.' },
  cancel_replacement: { caps: ['defect_approve'], fields: ['qty', 'reason'], when: (c) => c.status !== 'CLOSED' && waiting(c) > 0, hint: 'Bỏ phần giao bù chưa giao.' },
  close: { caps: ['defect_approve'], fields: ['reason'], when: (c) => c.status !== 'CLOSED' && c.open === 0 && waiting(c) === 0, hint: 'Mọi lượng đã được giải quyết.' },
  reopen: { caps: ['defect_approve'], fields: ['reason'], when: (c) => c.status === 'CLOSED', hint: 'Mở lại case đã đóng.' },
}

export function CaseDetailModal({ id, onClose }: { id: string; onClose: () => void }) {
  const can = useCapabilities()
  const perms = usePermissions()
  const refresh = useRefresh()
  const [lot, setLot] = useState<string | null>(null)
  const [refusal, setRefusal] = useState<unknown>(null) // survives the form remounting when the case version changes
  const q = useQuery({ queryKey: ['production', 'case', id], queryFn: () => get<CaseDetail>(`/production/defect-cases/${id}`) })
  const c = q.data
  const reinspect = useMutation({ meta: { success: 'Đã tạo lô QC kiểm lại.' },
    mutationFn: () => post<BatchDetail>('/production/qc-batches', { source_ids: [c!.source.id], round: 're_qc', case_id: c!.id }),
    onSuccess: (b) => { refresh(); setLot(b.id) },
  })
  const attach = useMutation({ meta: { success: 'Đã tải tệp lên hồ sơ hàng lỗi.' }, mutationFn: ({ files, kind }: { files: File[]; kind: string }) => sendForm(`/production/defect-cases/${id}/files`, filesForm(files, { kind })), onSuccess: refresh })
  if (lot) return <QcBatchModal id={lot} onClose={() => setLot(null)} />
  const openLot = c?.reinspections.find((x) => x.state !== 'approved')
  return (
    <Modal open wide title={c ? `${c.code} · ${c.sku} ${c.color} ${c.size}` : 'Case hàng lỗi'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {c && (
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center gap-2"><Badge tone={CASE_STATUS[c.status].tone}>{CASE_STATUS[c.status].label}</Badge><Badge>{c.plan_label}</Badge>{c.overdue && <Badge tone="red">Quá hạn trả</Badge>}{c.parent && <Badge tone="blue">Tách từ {c.parent}</Badge>}</div>
          <p>{c.supplier} · {c.order_id ? <Link className="underline" to={`/production/orders?order=${c.order_id}`}>{c.order_code}</Link> : 'chưa đối chiếu lệnh'} · nguồn {c.receipt_number || '—'} · chuẩn <b>{c.standard}</b> · lỗi {c.defect_names.join(', ')}{c.severity && ` (${c.severity})`}
            {c.location && ` · vị trí ${c.location}`}{c.assignee && ` · ${c.assignee}`}{c.due_date && ` · hạn ${fmtDate(c.due_date)}`} · {c.age_days} ngày</p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {([['SL đầu', c.initial], ['Còn mở', c.open], ['Chờ xử lý tại kho', c.held], ['Đang ở xưởng', c.workshop], ['Chờ tái QC', c.reqc], ['Loại chờ quyết định', c.rejected_pending], ['Đạt lại', c.accepted], ['Đã loại / hoàn trả', c.rejected], ['Tách sang case con', c.split], ['Giao bù đã duyệt', c.replacement_approved], ['Giao bù đã nhận', c.replacement_delivered]] as const).map(([k, v]) => (
              <div key={k} className="rounded-lg border border-ink-100 p-2"><div className="text-[11px] text-ink-500">{k}</div><div className="num text-lg font-bold">{fmtNum(v)}</div></div>
            ))}
          </div>
          {c.children.length > 0 && <p>Case con: {c.children.map((x) => <Link key={x.id} className="mr-2 underline" to={`/production/defects?case=${x.id}`}>{x.code} (mở {x.open}/{x.initial})</Link>)}</p>}

          <section className="space-y-1">
            <h4 className="font-semibold">Biên bản QC và ảnh lỗi</h4>
            <p><button type="button" className="underline" onClick={() => setLot(c.qc_batch.id)}>{c.qc_batch.code}</button>{c.reinspections.map((x) => <button key={x.id} type="button" className="ml-2 underline" onClick={() => setLot(x.id)}>{x.code} (tái QC · {BATCH_STATE[x.state].label})</button>)}</p>
            <Files files={c.qc_batch.files} />
            <Files files={c.files} empty="Case chưa có tệp riêng." />
            {c.status !== 'CLOSED' && (can('defect_handle') || can('defect_approve') || can('qc_record')) && <div className="flex flex-wrap gap-2">{Object.entries(c.file_kinds).map(([kind, label]) => <PickFiles key={kind} label={label} accept={kind === 'defect_photo' || kind === 'repair_photo' ? undefined : 'image/jpeg,image/png,image/webp,application/pdf'} onPick={(files) => attach.mutate({ files, kind })} />)}</div>}
            <ErrorBox error={attach.error} />
          </section>

          {c.reqc > 0 && can('qc_record') && (
            <div><Button type="button" disabled={!!openLot} loading={reinspect.isPending} onClick={() => reinspect.mutate()}><PackageCheck className="h-4 w-4" />Tái QC {fmtNum(c.reqc)} sản phẩm đã về</Button>{openLot && <span className="ml-2 text-xs text-ink-500">Đang có lô {openLot.code} chưa duyệt.</span>}<ErrorBox error={reinspect.error} /></div>
          )}
          <ActionForm key={`${c.id}-${c.version}`} data={c} onRefusal={setRefusal} />
          <ErrorBox error={refusal} />
          {waiting(c) > 0 && perms.receive && <Replacement key={`rep-${c.id}-${c.version}`} data={c} />}

          <section>
            <h4 className="mb-1 font-semibold">Lịch sử xử lý (chỉ ghi thêm)</h4>
            {!c.actions.length ? <p className="text-ink-500">Chưa có thao tác.</p> : (
              <ol className="space-y-1">{c.actions.map((a) => <li key={a.id} className="rounded-lg border border-ink-100 px-3 py-1.5"><b>{ACTION_LABEL[a.action] ?? a.action}</b>{a.qty > 0 && ` · ${fmtNum(a.qty)} sp`} <span className="text-ink-500">· {fmtDate(a.date)} · {a.actor}{a.executor && ` · đơn vị thực hiện: ${a.executor.name}`}{a.document_ref && ` · phiếu ${a.document_ref}`}{a.reason && ` · ${a.reason}`}</span>{a.moves.length > 0 && <div className="text-xs text-ink-500">{a.moves.map(([from, to, n]) => `${c.bucket_labels[from]} → ${c.bucket_labels[to]}: ${n}`).join(' · ')}</div>}</li>)}</ol>
            )}
          </section>
        </div>
      )}
    </Modal>
  )
}

function ActionForm({ data, onRefusal }: { data: CaseDetail; onRefusal: (e: unknown) => void }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const keyed = useKeyedPost()
  const allowed = Object.keys(SPECS).filter((k) => SPECS[k].caps.some(can) && SPECS[k].when(data))
  const [action, setAction] = useState('')
  const [f, setF] = useState({ qty: '', plan: data.plan || 'REPAIR', location: data.location, due_date: data.due_date ?? '', document_ref: '', reason: '', assignee: data.assignee, bucket: data.held ? 'held' : 'rejected_pending', file_ids: [] as string[], executor_id: data.executors.find((x) => x.name.trim().toLowerCase() === data.supplier.trim().toLowerCase())?.id ?? '' })
  const spec = SPECS[action]
  const run = useMutation({ meta: { success: 'Đã ghi nhận bước xử lý hàng lỗi.' },
    mutationFn: () => {
      const has = (n: Need) => spec.fields.includes(n)
      return keyed(`/production/defect-cases/${data.id}/actions`, {
        action, version: data.version, ...(has('qty') ? { qty: Number(f.qty) || 0 } : {}), ...(has('plan') ? { plan: f.plan } : {}), ...(has('location') ? { location: f.location } : {}),
        ...(has('due') && f.due_date ? { due_date: f.due_date } : {}), ...(has('document') ? { document_ref: f.document_ref } : {}), ...(has('reason') ? { reason: f.reason } : {}),
        ...(has('assignee') ? { assignee: f.assignee } : {}), ...(has('bucket') ? { bucket: f.bucket } : {}), ...(has('files') ? { file_ids: f.file_ids } : {}), ...(has('executor') && f.executor_id ? { executor_id: f.executor_id } : {}),
      })
    },
    onMutate: () => onRefusal(null),
    onSuccess: () => { setAction(''); refresh() },
    onError: (e) => { onRefusal(e); refresh() },
  })
  if (!allowed.length) return null
  const need = (n: Need) => spec?.fields.includes(n)
  return (
    <section className="space-y-2 rounded-lg border border-brand-200 p-3">
      <Field label="Thao tác tiếp theo"><select value={action} onChange={(e) => { setAction(e.target.value); onRefusal(null) }}><option value="">Chọn thao tác</option>{allowed.map((k) => <option key={k} value={k}>{ACTION_LABEL[k]}</option>)}</select></Field>
      {spec && <>
        <p className="text-xs text-ink-500">{spec.hint}</p>
        <div className="grid gap-2 sm:grid-cols-3">
          {need('plan') && <Field label="Phương án"><select value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })}>{Object.entries(data.plans).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>}
          {need('executor') && <Field label={EXECUTOR_LABEL[action] ?? 'Đơn vị thực hiện'} hint={data.executors.length ? 'Nhà cung cấp / xưởng trong Master Data. Có thể để trống.' : 'Chưa có nhà cung cấp đang hoạt động trong Master Data.'}><select value={f.executor_id} onChange={(e) => setF({ ...f, executor_id: e.target.value })}><option value="">Chưa chọn</option>{data.executors.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>}
          {need('qty') && <Field label="Số lượng"><input className="num text-right" inputMode="numeric" value={f.qty} onChange={(e) => setF({ ...f, qty: e.target.value })} /></Field>}
          {need('bucket') && <Field label="Tách từ"><select value={f.bucket} onChange={(e) => setF({ ...f, bucket: e.target.value })}><option value="held">Chờ xử lý tại kho</option><option value="rejected_pending">Loại chờ quyết định</option></select></Field>}
          {need('location') && <Field label="Nơi sửa / vị trí hàng"><input value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} /></Field>}
          {need('assignee') && <Field label="Người xử lý"><input value={f.assignee} onChange={(e) => setF({ ...f, assignee: e.target.value })} /></Field>}
          {need('due') && <Field label="Hạn"><input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>}
          {need('document') && <Field label="Số phiếu / chứng từ"><input value={f.document_ref} onChange={(e) => setF({ ...f, document_ref: e.target.value })} /></Field>}
        </div>
        {need('reason') && <Field label="Lý do (bắt buộc)"><input value={f.reason} maxLength={450} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>}
        {need('files') && <div><b>Biên bản / ảnh đính kèm</b>{!data.files.length && <p className="text-xs text-amber-800">Tải tệp ở mục "Biên bản QC và ảnh lỗi" trước.</p>}<div className="flex flex-wrap gap-3">{data.files.map((x) => <label key={x.id} className="flex items-center gap-1 text-xs"><input type="checkbox" checked={f.file_ids.includes(x.id)} onChange={(e) => setF({ ...f, file_ids: e.target.checked ? [...f.file_ids, x.id] : f.file_ids.filter((y) => y !== x.id) })} />{x.name}</label>)}</div></div>}
        <Button type="button" loading={run.isPending} onClick={() => run.mutate()}>{ACTION_LABEL[action]}</Button>
      </>}
    </section>
  )
}

interface ReplacementPreview { id: string; order_code: string; sku: string; color: string; size: string; qty: number; ordered: number; received_before: number; received_after: number; physical_excess_after: number; standard: string; explain: string }

function Replacement({ data }: { data: CaseDetail }) {
  const refresh = useRefresh()
  const keyed = useKeyedPost<{ number: string; received: number }>()
  const [qty, setQty] = useState(String(waiting(data)))
  const [day, setDay] = useState(today())
  const preview = useMutation({ mutationFn: () => post<ReplacementPreview>(`/production/defect-cases/${data.id}/replacement/preview`, { qty: Number(qty) || 0, date: day }) })
  const confirm = useMutation({ mutationFn: () => keyed(`/production/defect-cases/${data.id}/replacement/confirm`, { preview_id: preview.data!.id }), onSuccess: refresh })
  const p = preview.data
  return (
    <section className="space-y-2 rounded-lg border border-sky-200 bg-sky-50 p-3">
      <h4 className="font-semibold">Nhận hàng MỚI giao bù (còn được giao {fmtNum(waiting(data))})</h4>
      <p className="text-xs">Khác với "Nhận lại hàng sửa": đây là sản phẩm khác, số nhận mới tăng, số đặt giữ nguyên, QC kiểm thành nguồn riêng.</p>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Số lượng"><input className="num !w-24 text-right" inputMode="numeric" value={qty} onChange={(e) => { setQty(e.target.value); preview.reset() }} /></Field>
        <Field label="Ngày hàng về"><input type="date" max={today()} value={day} onChange={(e) => { setDay(e.target.value); preview.reset() }} /></Field>
        <Button type="button" size="sm" variant="secondary" loading={preview.isPending} onClick={() => preview.mutate()}>Xem trước</Button>
      </div>
      {p && !confirm.isSuccess && <Notice tone="warning">{p.order_code} · {p.sku} {p.color} {p.size}: nhận mới {fmtNum(p.received_before)} → <b>{fmtNum(p.received_after)}</b> / đặt {fmtNum(p.ordered)} (giao dư vật lý {fmtNum(p.physical_excess_after)}) · chuẩn {p.standard}.
        <div className="mt-2"><Button type="button" size="sm" loading={confirm.isPending} onClick={() => confirm.mutate()}><PackagePlus className="h-4 w-4" />Xác nhận nhận hàng giao bù</Button></div></Notice>}
      {confirm.data && <Notice tone="success">Đã ghi phiếu {confirm.data.number}: {fmtNum(confirm.data.received)} sản phẩm mới. Tiếp theo: QC nguồn mới này.</Notice>}
      <ErrorBox error={preview.error ?? confirm.error} />
    </section>
  )
}
