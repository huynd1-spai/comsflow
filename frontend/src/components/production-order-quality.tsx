// Order sections of the new flow: standard per line + confirmation gate, delivery schedule by batch, approved closing.
import { useMutation, useQuery } from '@tanstack/react-query'
import { Lock, Plus, ShieldCheck, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { get, post, put } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import type { Order } from './production-model'
import { useCapabilities, useRefresh } from './production-quality-parts'
import type { ClosingCheck, OrderStandards, ScheduleHistoryLine } from './production-quality-model'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, useConfirm } from './ui'
import { MissingStandards } from './production-missing-standards'

export function StandardsSection({ order }: { order: Order }) {
  const [ask, askDialog] = useConfirm()
  const can = useCapabilities()
  const refresh = useRefresh()
  const confirmed = !!order.confirmation
  const [changing, setChanging] = useState(false)
  const [picked, setPicked] = useState<Record<number, string>>({})
  const [reason, setReason] = useState('')
  const [status, setStatus] = useState('Đã xác nhận')
  const needInfo = !order.closure && !order.deleted_at && !order.cancelled && (!confirmed || changing)
  const q = useQuery({ queryKey: ['production', 'order-standards', order.id, order.version], queryFn: () => get<OrderStandards>(`/production/orders/${order.id}/standards`), enabled: needInfo })
  const bindings = () => Object.entries(picked).map(([line, v]) => ({ line_id: Number(line), sample_version_id: v || null }))
  const bind = useMutation({ meta: { success: 'Đã lưu chuẩn mẫu của lệnh.' },
    mutationFn: () => put(`/production/orders/${order.id}/bindings`, { version: order.version, reason, bindings: bindings() }),
    onSuccess: () => { setPicked({}); setChanging(false); setReason(''); refresh() },
  })
  const confirm = useMutation({ meta: { success: 'Đã xác nhận lệnh sản xuất.' }, mutationFn: () => post(`/production/orders/${order.id}/confirm`, { version: order.version, reason, status, allow_missing: true }), onSuccess: refresh })
  const canPick = confirmed ? can('order_approve') : can('order_edit') || can('order_approve')
  // lines with no sample at all can be accepted; two matching samples still need a choice
  const noSample = (q.data?.lines ?? []).filter((l) => l.how === 'missing')
  const unresolved = (q.data?.lines ?? []).filter((l) => l.problem && l.how !== 'missing').length
  return (
    <section className="space-y-2" aria-label="Chuẩn mẫu của lệnh">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="font-semibold">Chuẩn mẫu từng dòng</h4>
        {confirmed ? <Badge tone="green">Đã lên chính thức bởi {order.confirmation!.by} · {fmtDate(order.confirmation!.at.slice(0, 10))}</Badge>
          : order.legacy && order.status !== 'Nháp' ? <Badge tone="gray">Lệnh cũ · chưa liên kết chuẩn</Badge> : <Badge tone="amber">Chưa lên chính thức</Badge>}
        {confirmed && canPick && !order.closure && <Button type="button" size="sm" variant="ghost" onClick={() => setChanging(!changing)}>{changing ? 'Đóng' : 'Đổi chuẩn (cần duyệt)'}</Button>}
      </div>
      {order.legacy && !confirmed && order.status !== 'Nháp' && <Notice tone="info">Lệnh có từ trước khi có cổng mẫu chốt: vẫn nhận hàng được; QC treo cho tới khi có chuẩn được duyệt. Hệ thống không tự áp mẫu mới nhất.</Notice>}
      <ul className="divide-y divide-ink-100 rounded-lg border border-ink-100">
        {order.lines.map((l) => {
          const info = q.data?.lines.find((x) => x.line_id === l.id)
          return (
            <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
              <span className="min-w-0"><b>{l.sku}</b> {l.color} <Badge>{l.size}</Badge></span>
              <span className="flex min-w-0 flex-wrap items-center gap-2">
                {l.standard ? <Link to={`/production/samples?sample=${l.standard.sample_id}`}><Badge tone={l.standard.approved ? 'green' : 'blue'}><Lock className="mr-1 h-3 w-3" />{l.standard.label}{l.standard.approved ? ' đã chốt' : ' (chọn, chờ duyệt)'}</Badge></Link>
                  : <span className="text-xs text-amber-800">{info?.how === 'effective' ? `Sẽ gắn ${info.resolved_label} (đang hiệu lực) khi duyệt` : info?.problem || 'Chưa gắn chuẩn'}</span>}
                {needInfo && canPick && info && info.options.length > 0 && (
                  <select className="!w-52" aria-label={`Chọn chuẩn ${l.sku} ${l.color} ${l.size}`} value={picked[l.id] ?? info.chosen ?? ''} onChange={(e) => setPicked({ ...picked, [l.id]: e.target.value })}>
                    <option value="">{confirmed ? 'Giữ chuẩn hiện tại' : 'Theo bản đang hiệu lực'}</option>{info.options.map((o) => <option key={o.version_id} value={o.version_id}>{o.label}{o.effective ? ' · hiệu lực' : ''}</option>)}
                  </select>
                )}
              </span>
            </li>
          )
        })}
      </ul>
      {needInfo && q.isLoading && <Spinner />}
      <ErrorBox error={q.error} />
      {needInfo && canPick && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label={confirmed ? 'Lý do đổi chuẩn (bắt buộc)' : 'Ghi chú duyệt'} className="min-w-[14rem] flex-1"><input value={reason} maxLength={450} onChange={(e) => setReason(e.target.value)} /></Field>
          {Object.keys(picked).length > 0 && <Button type="button" size="sm" variant="secondary" disabled={confirmed && (reason.trim().length < 3 || bindings().some((b) => !b.sample_version_id))} loading={bind.isPending} onClick={() => bind.mutate()}>Lưu chuẩn đã chọn</Button>}
          {!confirmed && can('order_approve') && <>
            <Field label="Trạng thái sau duyệt"><select value={status} onChange={(e) => setStatus(e.target.value)}><option>Đã xác nhận</option><option>Đã gửi xưởng</option><option>Đang sản xuất</option></select></Field>
            <Button type="button" disabled={!q.data || unresolved > 0 || Object.keys(picked).length > 0} loading={confirm.isPending} onClick={() => ask({ title: 'Lên lệnh chính thức?', confirmLabel: 'Lên chính thức', body: <div className="space-y-2"><p>Bạn chắc chắn đã kiểm tra kỹ và muốn đưa lệnh <b>{order.code}</b> vào sản xuất? Lệnh chuyển sang <b>{status}</b>; sau đó muốn sửa số lượng hay đổi mẫu chốt cần quyền duyệt.</p><MissingStandards lines={noSample.map((l) => ({ ...l, how: 'missing' }))} /></div>, onConfirm: () => confirm.mutate() })}><ShieldCheck className="h-4 w-4" />Lên chính thức</Button>
          </>}
        </div>
      )}
      {!confirmed && unresolved > 0 && <p className="text-xs text-amber-800">{unresolved} dòng có nhiều mẫu chốt cùng phù hợp: chọn mẫu rồi bấm “Lưu chuẩn đã chọn” trước khi lên chính thức.</p>}
      {!confirmed && !unresolved && noSample.length > 0 && <p className="text-xs text-amber-800">{noSample.length} dòng chưa có mẫu chốt: vẫn lên chính thức được, QC của các dòng này treo đến khi có mẫu chốt.</p>}
      {changing && <p className="text-xs text-ink-500">Chuẩn mới chỉ áp cho lần nhận sau. Hàng đã nhận và kết quả QC đã duyệt giữ nguyên chuẩn cũ.</p>}
      <ErrorBox error={bind.error ?? confirm.error} />
      {askDialog}
    </section>
  )
}

interface DraftBatch { qty: string; due: string }

export function ScheduleSection({ order }: { order: Order }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const [editing, setEditing] = useState(false)
  const [plan, setPlan] = useState<Record<number, DraftBatch[]>>({})
  const [reason, setReason] = useState('')
  const batches = order.schedule ?? []
  const allowed = !order.closure && !order.deleted_at && !order.cancelled && (order.confirmation ? can('order_approve') : can('order_edit') || can('order_approve'))
  const start = () => {
    setPlan(Object.fromEntries(order.lines.map((l) => {
      const mine = batches.filter((b) => b.line_id === l.id && b.kind === 'original')
      return [l.id, mine.length ? mine.map((b) => ({ qty: String(b.qty), due: b.due_date })) : [{ qty: String(l.qty), due: order.delivery ?? '' }]]
    })))
    setEditing(true)
  }
  const save = useMutation({ meta: { success: 'Đã lưu lịch giao.' },
    mutationFn: () => put(`/production/orders/${order.id}/schedule`, {
      version: order.version, reason,
      lines: Object.entries(plan).map(([line, list]) => ({ line_id: Number(line), batches: list.filter((b) => b.due && Number(b.qty) > 0).map((b) => ({ qty: Number(b.qty), due: b.due })) })).filter((x) => x.batches.length),
    }),
    onSuccess: () => { setEditing(false); setReason(''); refresh() },
  })
  const name = (lineId: number) => { const l = order.lines.find((x) => x.id === lineId); return l ? `${l.sku} ${l.color} ${l.size}` : `Dòng ${lineId}` }
  return (
    <section className="space-y-2" aria-label="Lịch giao theo đợt">
      <div className="flex flex-wrap items-center gap-2"><h4 className="font-semibold">Lịch giao theo đợt</h4>{allowed && !editing && <Button type="button" size="sm" variant="secondary" onClick={start}>{batches.length ? 'Đổi lịch' : 'Lập lịch giao'}</Button>}</div>
      {!batches.length && !editing && <p className="text-ink-500">Chưa có lịch theo đợt: chỉ số đúng hạn coi là "chưa đủ dữ liệu", không suy từ một ngày hẹn chung.</p>}
      {batches.length > 0 && !editing && (
        <Table head={[{ label: 'Dòng / đợt' }, { label: 'SL hẹn', right: true }, { label: 'Ngày hẹn' }, { label: 'Đã nhận mới', right: true }, { label: 'Đúng hạn', right: true }, { label: 'Tình trạng' }, { label: 'Bản lịch' }]}>
          {batches.map((b) => <tr key={b.id}><Td>{name(b.line_id)} · {b.kind === 'replacement' ? 'giao bù hàng loại' : `đợt ${b.batch_no}`}</Td><Td right>{fmtNum(b.qty)}</Td><Td className="whitespace-nowrap">{fmtDate(b.due_date)}</Td><Td right>{fmtNum(b.assigned)}</Td><Td right>{fmtNum(b.on_time)}</Td><Td><Badge tone={b.waiting === 0 ? 'green' : b.state.startsWith('Quá hạn') ? 'red' : 'amber'}>{b.waiting === 0 ? b.state : `${b.state} ${fmtNum(b.waiting)}`}</Badge></Td><Td className="text-xs text-ink-500">v{b.baseline} · {b.approved_by}{b.reason && ` · ${b.reason}`}</Td></tr>)}
        </Table>
      )}
      {!editing && <ScheduleHistory history={order.schedule_history ?? []} name={name} />}
      {editing && (
        <div className="space-y-3 rounded-lg border border-ink-100 p-3">
          {order.lines.map((l) => {
            const list = plan[l.id] ?? []
            const total = list.reduce((n, b) => n + (Number(b.qty) || 0), 0)
            const edit = (i: number, p: Partial<DraftBatch>) => setPlan({ ...plan, [l.id]: list.map((b, n) => (n === i ? { ...b, ...p } : b)) })
            return (
              <div key={l.id} className="space-y-1">
                <b>{name(l.id)}</b> <span className={total > l.qty ? 'text-rose-700' : 'text-ink-500'}>· lên lịch {fmtNum(total)} / {fmtNum(l.qty)}</span>
                {list.map((b, i) => (
                  <div key={i} className="flex flex-wrap items-center gap-2">
                    <input className="num !w-24 text-right" inputMode="numeric" aria-label={`Số lượng đợt ${i + 1} ${name(l.id)}`} value={b.qty} onChange={(e) => edit(i, { qty: e.target.value })} />
                    <input type="date" className="!w-44" aria-label={`Ngày hẹn đợt ${i + 1} ${name(l.id)}`} value={b.due} onChange={(e) => edit(i, { due: e.target.value })} />
                    <Button type="button" size="sm" variant="ghost" aria-label={`Bỏ đợt ${i + 1}`} onClick={() => setPlan({ ...plan, [l.id]: list.filter((_, n) => n !== i) })}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                  </div>
                ))}
                <Button type="button" size="sm" variant="ghost" onClick={() => setPlan({ ...plan, [l.id]: [...list, { qty: String(Math.max(0, l.qty - total)), due: '' }] })}><Plus className="h-3.5 w-3.5" />Thêm đợt</Button>
              </div>
            )
          })}
          <Field label="Lý do đổi lịch (bắt buộc khi lệnh đã xác nhận hoặc đã có lịch)"><input value={reason} maxLength={450} onChange={(e) => setReason(e.target.value)} /></Field>
          <p className="text-xs text-ink-500">Hạn tính đến hết ngày theo giờ Việt Nam. Bản lịch cũ được giữ lại; dòng để trống ngày thì giữ lịch hiện tại.</p>
          <div className="flex gap-2"><Button type="button" size="sm" loading={save.isPending} onClick={() => save.mutate()}>Lưu bản lịch mới</Button><Button type="button" size="sm" variant="secondary" onClick={() => setEditing(false)}>Hủy</Button></div>
          <ErrorBox error={save.error} />
        </div>
      )}
    </section>
  )
}

/** Re-promised dates stay visible: on-time is measured against version 1 (the baseline), so a later promise never hides lateness. */
function ScheduleHistory({ history, name }: { history: ScheduleHistoryLine[]; name: (lineId: number) => string }) {
  const changed = history.filter((h) => h.versions.length > 1)
  if (!changed.length) return null
  return (
    <details className="rounded-lg border border-ink-100 p-3 text-sm">
      <summary className="cursor-pointer font-semibold">Lịch sử đổi hẹn · {changed.length} dòng đã đổi (đúng hạn tính theo lịch gốc)</summary>
      <div className="mt-2 space-y-3">
        {changed.map((h) => (
          <div key={h.line_id}>
            <b>{name(h.line_id)}</b>{h.slip_days > 0 && <span className="ml-2"><Badge tone="amber" icon={false}>trễ so với hẹn gốc {h.slip_days} ngày</Badge></span>}
            <ol className="mt-1 list-none space-y-1 pl-0">
              {h.versions.map((v) => (
                <li key={v.version} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <Badge tone={v.is_baseline ? 'brand' : v.is_current ? 'green' : 'gray'} icon={false}>{v.is_baseline ? 'Lịch gốc' : v.is_current ? 'Hiện hành' : `Bản ${v.version}`}</Badge>
                  <span>{v.batches.map((b) => `${fmtNum(b.qty)} · ${fmtDate(b.due_date)}`).join('  |  ')}</span>
                  <span className="text-xs text-ink-500">{fmtDate(v.at)} · {v.by || '—'}{v.reason ? ` · ${v.reason}` : ''}</span>
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>
    </details>
  )
}

export function ClosingSection({ order }: { order: Order }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const reopen = useMutation({ meta: { success: 'Đã mở lại lệnh.' }, mutationFn: () => post(`/production/orders/${order.id}/reopen-closure`, { version: order.version, reason }), onSuccess: () => { setReason(''); refresh() } })
  if (order.deleted_at || (!order.confirmation && order.status === 'Nháp')) return null
  if (order.closure) return (
    <section className="space-y-2">
      <Notice tone="success"><b>Hoàn tất có duyệt</b> bởi {order.closure.by} · {fmtDate(order.closure.at.slice(0, 10))}: {order.closure.reason}{order.closure.summary.exception && ` — có ngoại lệ: thiếu đạt ${fmtNum(order.closure.summary.totals.shortage_quality)}, chưa giao ${fmtNum(order.closure.summary.totals.shortage_physical)}, giao dư ${fmtNum(order.closure.summary.totals.excess)}.`}</Notice>
      {can('order_approve') && <div className="flex flex-wrap items-end gap-2"><Field label="Lý do mở lại" className="min-w-[14rem] flex-1"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Button type="button" size="sm" variant="secondary" disabled={reason.trim().length < 3} loading={reopen.isPending} onClick={() => reopen.mutate()}>Mở lại lệnh</Button></div>}
      <ErrorBox error={reopen.error} />
    </section>
  )
  if (!can('order_approve')) return null
  return (
    <section>
      <Button type="button" size="sm" variant="secondary" onClick={() => setOpen(true)}>Chốt hoàn tất lệnh…</Button>
      {open && <CloseModal order={order} onClose={() => setOpen(false)} />}
    </section>
  )
}

function CloseModal({ order, onClose }: { order: Order; onClose: () => void }) {
  const refresh = useRefresh()
  const [reason, setReason] = useState('')
  const [accept, setAccept] = useState({ accept_shortage: false, accept_excess: false, accept_unassessed: false })
  const q = useQuery({ queryKey: ['production', 'closing', order.id, order.version], queryFn: () => get<ClosingCheck>(`/production/orders/${order.id}/closing-check`) })
  const close = useMutation({ meta: { success: 'Đã chốt hoàn tất lệnh.' }, mutationFn: () => post(`/production/orders/${order.id}/close`, { version: order.version, reason, ...accept }), onSuccess: () => { refresh(); onClose() } })
  const d = q.data
  const labels: Record<keyof typeof accept, string> = {
    accept_shortage: `Duyệt chốt thiếu: chưa giao ${fmtNum(d?.totals.shortage_physical)}, thiếu đạt QC ${fmtNum(d?.totals.shortage_quality)}`,
    accept_excess: `Đã quyết định phần dư: giao dư ${fmtNum(d?.totals.excess)}, đạt dư ${fmtNum(d?.totals.accepted_excess)}`,
    accept_unassessed: `Chấp nhận hàng chưa được đánh giá QC (chờ chuẩn ${fmtNum(d?.totals.blocked)}, hàng cũ ${fmtNum(d?.totals.legacy_unassessed)})`,
  }
  const needed = d ? (Object.keys(accept) as (keyof typeof accept)[]).filter((k) => d.needs[k]) : []
  return (
    <Modal open title={`Chốt hoàn tất ${order.code}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button disabled={!d || d.blockers.length > 0 || reason.trim().length < 3 || needed.some((k) => !accept[k])} loading={close.isPending} onClick={() => close.mutate()}>Duyệt chốt lệnh</Button></>}>
      <div className="space-y-3 text-sm">
        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} />
        {d && <>
          <p>Đặt {fmtNum(d.totals.ordered)} · nhận mới {fmtNum(d.totals.received)} · đạt QC {fmtNum(d.totals.accepted)} · loại {fmtNum(d.totals.rejected)}.</p>
          {d.blockers.length > 0 && <Notice tone="danger"><b>Chưa chốt được, còn việc treo:</b><ul className="list-disc pl-5">{d.blockers.map((b) => <li key={b}>{b}</li>)}</ul></Notice>}
          {needed.map((k) => <label key={k} className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={accept[k]} onChange={(e) => setAccept({ ...accept, [k]: e.target.checked })} />{labels[k]}</label>)}
          <Field label="Lý do / quyết định xử lý phần còn lại (bắt buộc)"><textarea rows={2} maxLength={450} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <p className="text-xs text-ink-500">Số đặt, biên nhận và kết quả QC giữ nguyên. Phần chưa giao được ghi là cam kết đã đóng, không còn trừ vào đề xuất gối.</p>
        </>}
        <ErrorBox error={close.error} />
      </div>
    </Modal>
  )
}
