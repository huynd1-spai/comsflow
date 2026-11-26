// Editing one incoming-goods slip: photos, bag table, allocation preview and confirmation. Shared by the manual page
// and the JSON import page.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, get, post, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Attachments, ImageViewer } from './production-images'
import { IncomingTable, newLine } from './production-incoming-table'
import { newId, type AllocationPlan, type DraftDetail, type ForecastTable, type IncomingForm, type Order } from './production-model'
import { saveFile, today, useLookups } from './production-parts'
import { Badge, Button, Card, ErrorBox, Field, Notice, Spinner, Table, Td } from './ui'

const emptyForm = (form: Partial<IncomingForm>): IncomingForm => ({ date: form.date ?? today(), note: form.note ?? '', supplier: form.supplier ?? '', include_drafts: !!form.include_drafts, include_paused: !!form.include_paused, rows: form.rows ?? [] })

export function SlipEditor({ id, onBack }: { id: string; onBack: () => void }) {
  const q = useQuery({ queryKey: ['production', 'slip', id], queryFn: () => get<DraftDetail>(`/production/incoming/${id}`), refetchOnMount: 'always' })
  if (q.isLoading) return <Spinner />
  if (!q.data) return <><ErrorBox error={q.error} onRetry={() => q.refetch()} /><Button variant="secondary" onClick={onBack}>Quay lại</Button></>
  return <Slip key={`${q.data.id}-${q.data.state}`} draft={q.data} onBack={onBack} reload={() => void q.refetch()} />
}

function Slip({ draft, onBack, reload }: { draft: DraftDetail; onBack: () => void; reload: () => void }) {
  const qc = useQueryClient()
  const lk = useLookups()
  const table = useQuery({ queryKey: ['production', 'forecast'], queryFn: () => get<ForecastTable>('/production/forecast') })
  const orders = useQuery({ queryKey: ['production', 'orders'], queryFn: () => get<Order[]>('/production/orders') })
  const aliases = useQuery({ queryKey: ['production', 'aliases'], queryFn: () => get<{ sku: string; raw_color: string; color: string }[]>('/production/color-aliases') })
  const locked = draft.state === 'confirmed'
  const [form, setForm] = useState<IncomingForm>(() => { const f = emptyForm(draft.form); return f.rows.length || locked ? f : { ...f, rows: newLine(newId(), '1') } })
  const [version, setVersion] = useState(draft.version)
  const [dirty, setDirty] = useState(false)
  const [plan, setPlan] = useState<AllocationPlan | null>(draft.result?.allocation ?? null)
  const [checked, setChecked] = useState(false)
  const [acceptUnmatched, setAcceptUnmatched] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [image, setImage] = useState(0)
  const edit = (next: IncomingForm) => { setForm(next); setDirty(true); setPlan(null); setChecked(false); setAcceptUnmatched(false); setMessage(''); setError('') }

  /** Rows with a quantity of 0 in a line that has other quantities are real zeros; untouched empty lines are dropped. */
  function validForm(): IncomingForm {
    const rows = form.rows.filter((r) => r.sku.trim() || r.color.trim() || (r.qty ?? 0) > 0)
    if (!rows.length) throw new Error('Phiếu chưa có dòng mã / màu nào.')
    if (rows.some((r) => !r.sku.trim() || !r.color.trim())) throw new Error('Mỗi dòng cần đủ mã và màu trên phiếu.')
    if (rows.length > 1000) throw new Error('Mỗi phiếu tối đa 250 dòng màu (1.000 ô size).')
    return { ...form, rows }
  }
  const fail = (e: unknown) => { setError(e instanceof ApiError ? '' : (e as Error).message); if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production', 'orders'] }) }

  const save = useMutation({
    mutationFn: async () => { const f = validForm(); const r = await put<{ version: number }>(`/production/incoming/${draft.id}`, { version, form: f }); return { r, f } },
    onSuccess: ({ r, f }) => { setVersion(r.version); setForm(f); setDirty(false); setPlan(null); setChecked(false); setMessage('Đã lưu nháp. Chưa ghi nhận hàng.'); void qc.invalidateQueries({ queryKey: ['production', 'slips'] }) },
    onError: fail,
  })
  const allocate = useMutation({
    mutationFn: async () => { const f = validForm(); return { p: await post<AllocationPlan>(`/production/incoming/${draft.id}/allocate`, { version, form: f }), f } },
    onSuccess: ({ p, f }) => { setForm(f); setPlan(p); setChecked(false); setAcceptUnmatched(false); setMessage(p.remaining ? `Còn ${fmtNum(p.remaining)} sản phẩm chưa phân bổ — xem lý do bên dưới.` : 'Đã tính phân bổ dự kiến. Kiểm tra bảng rồi xác nhận.') },
    onError: fail,
  })
  const positive = form.rows.filter((r) => (r.qty ?? 0) > 0)
  const needsPlan = positive.some((r) => r.mode !== 'manual')
  const blocked = !!plan?.unallocated.some((u) => !u.can_record_unmatched)
  const confirm = useMutation({
    mutationFn: () => {
      const f = validForm()
      if (!checked) throw new Error('Cần đánh dấu đã kiểm tra số lượng và phân bổ.')
      let list = plan?.orders
      if (needsPlan && !plan?.id) throw new Error('Bấm "Tự động cộng dồn — xem phân bổ" trước khi xác nhận.')
      if (!needsPlan && !plan?.id) {
        const ids = [...new Set(f.rows.filter((r) => (r.qty ?? 0) > 0).map((r) => r.order_id))]
        if (ids.some((x) => !x)) throw new Error('Chọn lệnh nhận cho mọi ô có hàng.')
        list = (ids as string[]).sort().map((oid) => {
          const o = orders.data?.find((x) => x.id === oid)
          if (!o) throw new Error('Lệnh đã chọn không còn; tải lại dữ liệu.')
          return { id: o.id, version: o.version }
        })
      }
      return post(`/production/incoming/${draft.id}/confirm`, { version, form: f, checked: true, accept_unmatched: acceptUnmatched, ...(plan?.id ? { preview_id: plan.id } : {}), orders: list ?? [] })
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['production'] }); reload() },
    onError: fail,
  })
  const suppliers = [...new Set([...(lk.data?.suppliers.map((s) => s.name) ?? []), ...(orders.data?.filter((o) => !o.deleted_at).map((o) => o.supplier) ?? [])])].sort()

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="secondary" onClick={() => { if (!dirty || window.confirm('Bỏ thay đổi chưa lưu?')) onBack() }}><ArrowLeft className="h-4 w-4" />Danh sách phiếu</Button>
        <Badge tone={locked ? 'green' : 'amber'}>{locked ? 'Đã ghi nhận — chỉ xem' : 'Phiếu nháp'}</Badge>
        <span className="text-sm text-ink-500">Người lập: {draft.by}</span>
      </div>
      {draft.json_source && (
        <Card title={`Chứng từ JSON: ${draft.json_source.document_id}`} actions={<Button size="sm" variant="secondary" onClick={() => void saveFile(`/production/incoming-json/${draft.id}/source`, 'phieu-hang-ve.json')}>Tải JSON nguồn</Button>}>
          <p className="text-sm">Tổng theo nguồn: <b>{fmtNum(draft.json_source.original_total)}</b> · Xưởng trong nguồn: {draft.json_source.document.supplier} · Người kiểm: {draft.json_source.document.checker || '—'}</p>
          {positive.reduce((n, r) => n + (r.qty ?? 0), 0) !== draft.json_source.original_total && <Notice tone="warning">Tổng đang nhập khác tổng trong JSON nguồn (nguồn không bị sửa).</Notice>}
        </Card>
      )}
      <Card title="1. Ảnh phiếu kiểm">
        {draft.images.length > 0 && (
          <div className="mb-3 space-y-2">
            <div className="flex flex-wrap gap-1">{draft.images.map((i, n) => <Button key={i.id} size="sm" variant={n === image ? 'primary' : 'secondary'} onClick={() => setImage(n)}>{i.name}</Button>)}</div>
            <ImageViewer key={draft.images[image]?.id} id={draft.images[image].id} name={draft.images[image].name} />
          </div>
        )}
        <details><summary className="cursor-pointer text-sm font-semibold">Thêm ảnh phiếu kiểm đính kèm</summary><div className="mt-2"><Attachments kind="draft" targetId={draft.id} defaultDate={draft.json_source?.document.inspection_date ?? form.date} /></div></details>
      </Card>

      <Card title="2. Nhập hàng và chọn cách cộng vào lệnh">
        <div className="mb-3 grid gap-3 sm:grid-cols-3">
          <Field label="Ngày thực nhận"><input type="date" disabled={locked} max={today()} value={form.date} onChange={(e) => edit({ ...form, date: e.target.value })} /></Field>
          <Field label="Nhà xưởng trả hàng" hint="Bắt buộc khi có nhiều xưởng cùng còn thiếu hoặc khi lưu hàng chưa đối chiếu."><input list="slip-suppliers" disabled={locked} value={form.supplier} maxLength={200} onChange={(e) => edit({ ...form, supplier: e.target.value, rows: form.rows.map((r) => ({ ...r, order_id: null, excess_order_id: null })) })} /></Field>
          <Field label="Ghi chú phiếu"><input disabled={locked} value={form.note} maxLength={1000} onChange={(e) => edit({ ...form, note: e.target.value })} /></Field>
        </div>
        <datalist id="slip-suppliers">{suppliers.map((s) => <option key={s} value={s} />)}</datalist>
        <IncomingTable rows={form.rows} catalogue={table.data?.items ?? []} orders={orders.data ?? []} aliases={aliases.data ?? []} supplier={form.supplier} locked={locked} onChange={(rows) => edit({ ...form, rows })} />
        {!locked && (
          <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={form.include_drafts} onChange={(e) => edit({ ...form, include_drafts: e.target.checked })} />Cho tự động cộng vào lệnh Nháp</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={form.include_paused} onChange={(e) => edit({ ...form, include_paused: e.target.checked })} />Cho tự động cộng vào lệnh Tạm dừng</label>
            <Button variant="secondary" loading={save.isPending} onClick={() => save.mutate()}>Lưu nháp</Button>
            <Button loading={allocate.isPending} onClick={() => allocate.mutate()}>Tự động cộng dồn — xem phân bổ</Button>
          </div>
        )}
      </Card>

      <div aria-live="polite">{message && <Notice tone="info">{message}</Notice>}</div>
      {error && <Notice tone="danger">{error}</Notice>}
      <ErrorBox error={[save.error, allocate.error, confirm.error].find((e) => e instanceof ApiError)} />

      {plan && <PlanView plan={plan} />}

      {!locked && (
        <Card title="3. Xác nhận ghi nhận hàng">
          <div className="space-y-2 text-sm">
            {!!plan?.remaining && !blocked && <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={acceptUnmatched} onChange={(e) => setAcceptUnmatched(e.target.checked)} /><span>Đồng ý lưu <b>{fmtNum(plan.remaining)}</b> sản phẩm vào sổ <b>chưa đối chiếu lệnh</b> (cần chọn nhà xưởng). Phần này không trừ nợ lệnh nào và không tạo SKU.</span></label>}
            {blocked && <Notice tone="danger">Có dòng bị chặn (chọn lệnh chưa đúng hoặc nhiều xưởng). Sửa lựa chọn, chọn xưởng, hoặc đổi dòng sang "Chưa đối chiếu lệnh" rồi tính lại.</Notice>}
            <label className="flex items-center gap-2"><input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />Tôi đã kiểm tra số lượng và phân bổ</label>
            <Button disabled={!checked || blocked || (needsPlan && !plan?.id) || (!!plan?.remaining && (!acceptUnmatched || !form.supplier.trim()))} loading={confirm.isPending} onClick={() => confirm.mutate()}>Xác nhận ghi nhận hàng</Button>
            <p className="text-ink-500">Mỗi lệnh tạo một biên nhận, ghi trong cùng một lần. Không tự cộng tồn kho. Phiếu đã ghi nhận không sửa được.</p>
          </div>
        </Card>
      )}
      {locked && draft.result && (
        <Card title="Kết quả đã ghi nhận">
          <p className="text-sm">Thực nhận <b>{fmtNum(draft.result.received)}</b> · vào lệnh <b>{fmtNum(draft.result.matched_received)}</b> · chưa đối chiếu <b>{fmtNum(draft.result.unmatched_received)}</b></p>
          <ul className="mt-2 space-y-1 text-sm">
            {draft.result.receipts.map((r) => <li key={r.order_id}><Link className="font-semibold text-brand-700 underline" to={`/production/history?order=${r.order_id}`}>{r.code}</Link> · {r.number} · {fmtNum(r.received)} sp</li>)}
            {draft.result.unmatched_items.map((u, i) => <li key={i}>Chưa đối chiếu: bao {u.bag || '—'} · {u.sku} · {u.color} · {u.size} · {u.qty}</li>)}
          </ul>
        </Card>
      )}
    </div>
  )
}

function PlanView({ plan }: { plan: AllocationPlan }) {
  return (
    <Card title="Bảng phân bổ" padded={false}>
      <p className="px-4 pt-3 text-sm">Nhập {fmtNum(plan.entered)} · vào lệnh {fmtNum(plan.allocated)} · chưa phân bổ {fmtNum(plan.remaining)} · giao dư {fmtNum(plan.excess)}</p>
      {plan.allocations.length > 0 && (
        <Table head={[{ label: 'Lệnh' }, { label: 'Mã · màu · size' }, { label: 'Còn thiếu trước', right: true }, { label: 'Nhận phiếu này', right: true }, { label: 'Còn thiếu sau', right: true }, { label: 'Giao dư', right: true }]}>
          {plan.allocations.map((a, i) => <tr key={i}><Td><b>{a.code}</b><div className="text-xs text-ink-500">{a.supplier}</div></Td><Td>{a.sku} · {a.color} · {a.size}</Td><Td right>{fmtNum(a.pending_before)}</Td><Td right className="font-semibold">{fmtNum(a.qty)}</Td><Td right>{fmtNum(a.pending_after)}</Td><Td right>{fmtNum(a.excess)}</Td></tr>)}
        </Table>
      )}
      {plan.unallocated.length > 0 && <div className="space-y-1 p-4">{plan.unallocated.map((u, i) => <Notice key={i} tone={u.can_record_unmatched ? 'warning' : 'danger'}><b>{u.sku} · {u.color} · {u.size}: {fmtNum(u.qty)}</b> — {u.reason}</Notice>)}</div>}
      {plan.balances.length > 0 && (
        <details className="px-4 pb-3 text-sm"><summary>Tổng còn thiếu theo SKU (gồm cả lệnh chưa cần phân bổ)</summary>
          {plan.balances.map((b) => <div key={b.variant_id}>{b.sku} · {b.color} · {b.size}: {fmtNum(b.pending_before)} → {fmtNum(b.pending_after)} (nhận {fmtNum(b.received_now)})</div>)}
        </details>
      )}
    </Card>
  )
}
