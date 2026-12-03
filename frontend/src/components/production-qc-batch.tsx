// One inspection lot: the locked standard, measurements, checklist, classified quantities, evidence and approval.
import { useMutation, useQuery } from '@tanstack/react-query'
import { Check, Plus, Send, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { get, post, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Files, History, PickFiles, filesForm, sendForm, useCapabilities, useKeyedPost, useRefresh } from './production-quality-parts'
import { useProductionSettings } from './production-stock-in-setting'
import { BATCH_STATE, DISPOSITION_LABEL, type BatchDetail, type Criteria, type Disposition, type QcAnswer, type QcContent, type QcLine, type QcMeasure, type SnapshotMeasurement } from './production-quality-model'
import { Badge, Button, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, useConfirm } from './ui'

const num = (v: string): number => (v.trim() === '' ? 0 : Math.max(0, Math.round(Number(v) || 0)))
const inBounds = (value: string, lower: string, upper: string): boolean | null => {
  const v = Number(value.replace(',', '.'))
  return value.trim() === '' || Number.isNaN(v) ? null : v >= Number(lower) && v <= Number(upper)
}

export function QcBatchModal({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['production', 'qc-batch', id], queryFn: () => get<BatchDetail>(`/production/qc-batches/${id}`) })
  const b = q.data
  // held here because a submit saves first: the new version remounts the editor, and the reason for a refusal must stay
  const [refusal, setRefusal] = useState<unknown>(null)
  return (
    <Modal open wide title={b ? `${b.round === 're_qc' ? 'Tái QC' : 'QC'} ${b.code} · ${b.sku} ${b.color} ${b.size}` : 'Lô QC'} onClose={onClose} footer={<Button variant="secondary" onClick={onClose}>Đóng</Button>}>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {b && <Body key={`${b.id}-${b.version}`} batch={b} onDiscarded={onClose} onRefusal={setRefusal} />}
      <div className="mt-2"><ErrorBox error={refusal} /></div>
    </Modal>
  )
}

function Body({ batch, onDiscarded, onRefusal }: { batch: BatchDetail; onDiscarded: () => void; onRefusal: (e: unknown) => void }) {
  const [ask, askDialog] = useConfirm()
  const can = useCapabilities()
  const refresh = useRefresh()
  const keyed = useKeyedPost()
  const criteria = useQuery({ queryKey: ['production', 'qc-criteria'], queryFn: () => get<Criteria>('/production/qc-criteria') })
  const standard = batch.standard.snapshot
  const points = (standard.measurements ?? []).filter((m) => m.sizes[batch.size] && (!m.colors.length || m.colors.some((c) => c.toLowerCase() === batch.color.toLowerCase())))
  const editable = batch.state === 'draft' && can('qc_record')
  const [c, setC] = useState<QcContent>(() => ({
    lines: batch.sources.map((s) => batch.content.lines.find((l) => l.source_id === s.id) ?? { source_id: s.id!, checked_qty: 0, dispositions: [] }),
    measurements: batch.content.measurements, checklist: batch.content.checklist, note: batch.content.note,
  }))
  const [pieces, setPieces] = useState(Math.max(1, ...batch.content.measurements.map((m) => m.sample_no)))
  const [reason, setReason] = useState('')
  const evidence = batch.files.filter((f) => f.kind === 'evidence' || f.kind === 'defect_photo')
  const body = (): QcContent => ({
    ...c,
    lines: c.lines.map((l) => ({ ...l, dispositions: l.dispositions.filter((d) => d.qty > 0) })).filter((l) => l.checked_qty > 0 || l.dispositions.length > 0),
    measurements: c.measurements.filter((m) => m.value.trim() !== ''),
    checklist: c.checklist.filter((a) => a.result),
  })
  const dirty = JSON.stringify(body()) !== JSON.stringify({ lines: batch.content.lines, measurements: batch.content.measurements, checklist: batch.content.checklist, note: batch.content.note })
  const save = useMutation({ meta: { success: 'Đã lưu nháp lô QC.' }, mutationFn: () => put<BatchDetail>(`/production/qc-batches/${batch.id}`, { version: batch.version, standard_hash: batch.standard.hash, content: body() }), onSuccess: refresh })
  const submit = useMutation({ meta: { success: 'Đã gửi lô QC chờ duyệt.' },
    mutationFn: async () => {
      const saved = dirty ? await put<BatchDetail>(`/production/qc-batches/${batch.id}`, { version: batch.version, standard_hash: batch.standard.hash, content: body() }) : batch
      return keyed(`/production/qc-batches/${batch.id}/submit`, { version: saved.version })
    },
    onMutate: () => onRefusal(null),
    onError: onRefusal,
    onSettled: refresh,
  })
  const stockIn = useProductionSettings().data?.stock_in
  const acceptedNow = batch.content.lines.reduce((n, l) => n + (l.dispositions.find((d) => d.disposition === 'accept')?.qty ?? 0), 0)
  const approve = useMutation({ meta: { success: 'Đã duyệt lô QC.' }, mutationFn: () => keyed(`/production/qc-batches/${batch.id}/approve`, { version: batch.version, note: reason }), onSuccess: refresh })
  const back = useMutation({ meta: { success: 'Đã trả lại lô QC để sửa.' }, mutationFn: () => post(`/production/qc-batches/${batch.id}/send-back`, { version: batch.version, reason }), onSuccess: refresh })
  const discard = useMutation({ meta: { success: 'Đã hủy bản nháp lô QC.' }, mutationFn: () => post(`/production/qc-batches/${batch.id}/discard`, { version: batch.version, reason }), onSuccess: () => { refresh(); onDiscarded() } })
  const attach = useMutation({ meta: { success: 'Đã tải tệp lên lô QC.' }, mutationFn: ({ files, kind }: { files: File[]; kind: string }) => sendForm(`/production/qc-batches/${batch.id}/files`, filesForm(files, { version: batch.version, kind })), onSuccess: refresh })

  const line = (sid: string, p: Partial<QcLine>) => setC((x) => ({ ...x, lines: x.lines.map((l) => (l.source_id === sid ? { ...l, ...p } : l)) }))
  const measure = (n: number, code: string) => c.measurements.find((m) => m.sample_no === n && m.code === code)
  const setMeasure = (n: number, point: SnapshotMeasurement, patch: Partial<QcMeasure>) => setC((x) => {
    const old = x.measurements.find((m) => m.sample_no === n && m.code === point.code) ?? { sample_no: n, code: point.code, size: batch.size, value: '', unit: point.unit, override: null }
    return { ...x, measurements: [...x.measurements.filter((m) => !(m.sample_no === n && m.code === point.code)), { ...old, ...patch }] }
  })
  const answer = (code: string) => c.checklist.find((a) => a.code === code)
  const setAnswer = (code: string, patch: Partial<QcAnswer>) => setC((x) => {
    const old = x.checklist.find((a) => a.code === code) ?? { code, result: '', note: '', override: null }
    return { ...x, checklist: [...x.checklist.filter((a) => a.code !== code), { ...old, ...patch }] }
  })
  const names = new Map(criteria.data?.defect_codes.map((d) => [d.code, d.name]))
  /** Each measured piece against the locked sample: every point inside lower–upper (or overridden by an approver) is a pass. */
  const verdicts = Array.from({ length: pieces }, (_, i) => i + 1).map((n) => {
    const cells = points.map((p) => ({ p, m: measure(n, p.code) })).map(({ p, m }) => ({ p, m, ok: inBounds(m?.value ?? '', p.sizes[batch.size].lower, p.sizes[batch.size].upper) }))
    const filled = cells.filter((x) => x.ok !== null)
    const off = cells.filter((x) => x.ok === false && !x.m?.override)
    return { n, started: filled.length > 0, complete: filled.length === points.length, off: off.map((x) => x.p.name), pass: filled.length === points.length && off.length === 0 }
  }).filter((v) => v.started)
  const measuredOk = verdicts.filter((v) => v.complete && v.pass).length
  const measuredBad = verdicts.filter((v) => v.complete && !v.pass).length
  const incomplete = verdicts.filter((v) => !v.complete).length
  const specCode = criteria.data?.defect_codes.find((d) => d.active && /thông số|so do|sai-ts/i.test(`${d.name} ${d.code}`))?.code ?? criteria.data?.defect_codes.find((d) => d.active)?.code ?? ''

  return (
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center gap-2"><Badge tone={BATCH_STATE[batch.state].tone}>{BATCH_STATE[batch.state].label}</Badge><Badge tone="green">Chuẩn: {batch.standard.label}</Badge><span className="break-all text-xs text-ink-500">mã băm {batch.standard.hash.slice(0, 16)}… · {batch.supplier}</span></div>
      <section className="space-y-1">
        <h4 className="font-semibold">Ảnh / tài liệu chuẩn đã khóa</h4>
        <Files files={batch.standard.files} empty="Chuẩn này không có tệp đính kèm." />
        {standard.material && <p className="text-ink-500">Chất liệu: {standard.material}</p>}
        {standard.acceptance && <p className="text-ink-500">Tiêu chí nghiệm thu: {standard.acceptance}</p>}
      </section>

      <section className="space-y-2">
        <h4 className="font-semibold">Số lượng thực kiểm và phân loại theo nguồn</h4>
        <p className="text-xs text-ink-500">Chỉ ghi số thực sự đã kiểm; không suy cả lô từ vài sản phẩm đo.</p>
        {editable && batch.sources.length > 1 && batch.round === 'first' && <LotHelper batch={batch} criteria={criteria.data} onApply={(lines) => setC((x) => ({ ...x, lines: x.lines.map((l) => lines.find((n) => n.source_id === l.source_id) ?? { ...l, checked_qty: 0, dispositions: [] }) }))} />}
        {batch.sources.map((s) => {
          const l = c.lines.find((x) => x.source_id === s.id)!
          const accepted = l.dispositions.find((d) => d.disposition === 'accept')?.qty ?? 0
          const bad = l.dispositions.filter((d) => d.disposition !== 'accept')
          const total = l.dispositions.reduce((n, d) => n + d.qty, 0)
          const parts = (acc: number, list: Disposition[]): Disposition[] => [...(acc ? [{ disposition: 'accept', qty: acc, defect_codes: [], severity: '', note: '' }] : []), ...list]
          const editBad = (i: number, p: Partial<Disposition>) => line(s.id!, { dispositions: parts(accepted, bad.map((d, n) => (n === i ? { ...d, ...p } : d))) })
          return (
            <fieldset key={s.id} disabled={!editable} className="space-y-2 rounded-lg border border-ink-100 p-3">
              <div><b>{s.receipt_number || 'Hàng chưa đối chiếu'}</b> {s.order_code && <Link className="underline" to={`/production/orders?order=${s.order_id}`}>{s.order_code}</Link>} <span className="text-ink-500">· nguồn {fmtNum(s.qty)} sp{batch.state !== 'approved' && ` · còn chờ kiểm ${fmtNum(batch.available[s.id!])}`}</span></div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                <Field label="Số thực kiểm"><input className="num text-right" inputMode="numeric" value={l.checked_qty || ''} onChange={(e) => line(s.id!, { checked_qty: num(e.target.value) })} /></Field>
                <Field label="Đạt"><input className="num text-right" inputMode="numeric" value={accepted || ''} onChange={(e) => line(s.id!, { dispositions: parts(num(e.target.value), bad) })} /></Field>
                <div className={`self-end pb-2 text-xs ${total !== l.checked_qty ? 'text-rose-700' : 'text-ink-500'}`}>Đã phân loại {fmtNum(total)} / thực kiểm {fmtNum(l.checked_qty)}</div>
              </div>
              {bad.map((d, i) => (
                <div key={i} className="space-y-1 rounded-lg bg-rose-50 p-2">
                  <div className="flex flex-wrap items-end gap-2">
                    <Field label="Phân loại"><select value={d.disposition} onChange={(e) => editBad(i, { disposition: e.target.value })}><option value="rework">Cần sửa</option><option value="reject">Loại / hỏng</option></select></Field>
                    <Field label="Số sản phẩm"><input className="num !w-24 text-right" inputMode="numeric" value={d.qty || ''} onChange={(e) => editBad(i, { qty: num(e.target.value) })} /></Field>
                    <Field label="Mức độ"><select value={d.severity} onChange={(e) => editBad(i, { severity: e.target.value })}><option value="">Chưa chọn</option>{criteria.data?.severities.map((x) => <option key={x}>{x}</option>)}</select></Field>
                    <Field label="Ghi chú" className="min-w-[10rem] flex-1"><input value={d.note} onChange={(e) => editBad(i, { note: e.target.value })} /></Field>
                    {editable && <Button type="button" size="sm" variant="ghost" aria-label="Bỏ dòng lỗi" onClick={() => line(s.id!, { dispositions: parts(accepted, bad.filter((_, n) => n !== i)) })}><Trash2 className="h-4 w-4 text-rose-600" /></Button>}
                  </div>
                  <div className="flex flex-wrap gap-x-3 gap-y-1">{criteria.data?.defect_codes.filter((x) => x.active || d.defect_codes.includes(x.code)).map((x) => <label key={x.code} className="flex items-center gap-1 text-xs"><input type="checkbox" checked={d.defect_codes.includes(x.code)} onChange={(e) => editBad(i, { defect_codes: e.target.checked ? [...d.defect_codes, x.code] : d.defect_codes.filter((y) => y !== x.code) })} />{x.name}</label>)}</div>
                  <p className="text-[11px] text-ink-500">Một nhóm sản phẩm có nhiều mã lỗi vẫn chỉ là {fmtNum(d.qty)} sản phẩm lỗi. Sản phẩm khác lỗi khác thì thêm dòng riêng.</p>
                </div>
              ))}
              {editable && <Button type="button" size="sm" variant="secondary" onClick={() => line(s.id!, { dispositions: parts(accepted, [...bad, { disposition: 'rework', qty: 0, defect_codes: [], severity: '', note: '' }]) })}><Plus className="h-3.5 w-3.5" />Thêm nhóm hàng lỗi</Button>}
              {batch.state === 'approved' && <div className="text-xs">{batch.dispositions.filter((d) => d.source_id === s.id).map((d, i) => <div key={i}>{DISPOSITION_LABEL[d.disposition]}: {fmtNum(d.qty)}{d.defect_codes.length > 0 && ` (${d.defect_codes.map((x) => names.get(x) ?? x).join(', ')})`}</div>)}</div>}
            </fieldset>
          )
        })}
      </section>

      {points.length > 0 && (
        <section className="space-y-2">
          <h4 className="font-semibold">Đo thông số (size {batch.size})</h4>
          {Array.from({ length: pieces }, (_, i) => i + 1).map((n) => (
            <div key={n} className="rounded-lg border border-ink-100 p-3">
              <b>Sản phẩm đo #{n}</b>
              <div className="mt-1 grid gap-2 sm:grid-cols-3">
                {points.map((p) => {
                  const spec = p.sizes[batch.size]
                  const m = measure(n, p.code)
                  const result = inBounds(m?.value ?? '', spec.lower, spec.upper)
                  return (
                    <div key={p.code} className="min-w-0">
                      <Field label={`${p.name} (${p.unit}) · ${spec.lower}–${spec.upper}`} hint={p.method}><input disabled={!editable} className="num text-right" inputMode="decimal" aria-label={`Đo ${p.code} sản phẩm ${n}`} value={m?.value ?? ''} onChange={(e) => setMeasure(n, p, { value: e.target.value.replace(',', '.') })} /></Field>
                      {result !== null && <Badge tone={result ? 'green' : m?.override ? 'amber' : 'red'}>{result ? 'Đạt' : m?.override ? 'Không đạt · có override' : 'Không đạt'}</Badge>}
                      {result === false && can('qc_approve') && editable && <OverrideFields value={m?.override ?? null} evidence={evidence} onChange={(o) => setMeasure(n, p, { override: o })} />}
                    </div>
                  )
                })}
              </div>
            </div>
          ))}
          {editable && <Button type="button" size="sm" variant="secondary" onClick={() => setPieces(pieces + 1)}><Plus className="h-3.5 w-3.5" />Đo thêm một sản phẩm</Button>}
        </section>
      )}

      {points.length > 0 && (
        <MeasureSummary batch={batch} editable={editable} verdicts={verdicts} ok={measuredOk} bad={measuredBad} incomplete={incomplete} code={specCode} codeName={names.get(specCode) ?? specCode}
          onApply={(lines) => setC((x) => ({ ...x, lines: x.lines.map((l) => lines.find((n) => n.source_id === l.source_id) ?? l) }))} />
      )}

      <section className="space-y-2">
        <h4 className="font-semibold">Checklist theo chuẩn</h4>
        {standard.checklist?.map((item) => {
          const a = answer(item.code)
          return (
            <div key={item.code} className="space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2"><span className="min-w-0 flex-1">{item.code} · {item.text}{item.required && ' *'}</span>
                <select disabled={!editable} className="!w-40" aria-label={`Kết quả ${item.code}`} value={a?.result ?? ''} onChange={(e) => setAnswer(item.code, { result: e.target.value })}><option value="">Chưa kiểm</option><option value="ok">Đạt</option><option value="fail">Không đạt</option><option value="na">Không áp dụng</option></select></div>
              {a?.result === 'fail' && can('qc_approve') && editable && <OverrideFields value={a.override} evidence={evidence} onChange={(o) => setAnswer(item.code, { override: o })} />}
            </div>
          )
        })}
      </section>

      <section className="space-y-2">
        <h4 className="font-semibold">Ảnh lỗi, biên bản và bằng chứng của lô này</h4>
        {editable && <div className="flex flex-wrap gap-2">{Object.entries(batch.file_kinds).map(([kind, label]) => <PickFiles key={kind} label={label} disabled={attach.isPending || dirty} accept={kind === 'defect_photo' ? undefined : 'image/jpeg,image/png,image/webp,application/pdf'} onPick={(files) => attach.mutate({ files, kind })} />)}</div>}
        {editable && dirty && <p className="text-xs text-amber-800">Lưu nháp trước khi tải tệp để không mất phần đang nhập.</p>}
        <Files files={batch.files} />
        <fieldset disabled={!editable}><Field label="Ghi chú lô"><input value={c.note} onChange={(e) => setC({ ...c, note: e.target.value })} /></Field></fieldset>
      </section>

      {batch.state !== 'approved' && batch.missing.length > 0 && <Notice tone="warning"><b>Còn thiếu để gửi duyệt (theo bản đã lưu):</b><ul className="list-disc pl-5">{batch.missing.map((m) => <li key={m}>{m}</li>)}</ul></Notice>}
      {batch.state === 'approved' && <Notice tone="success">Đã duyệt bởi {batch.approved_by}. Kết quả bất biến.{batch.result?.stock?.posted ? <> Đã nhập kho {fmtNum(batch.result.stock.qty)} sản phẩm đạt vào kho {batch.result.stock.warehouse_name}.</> : <> Chưa nhập kho (tắt thiết lập hoặc không có hàng đạt).</>}{batch.cases.length > 0 && <> Case hàng lỗi: {batch.cases.map((x) => <Link key={x.id} className="mr-2 underline" to={`/production/defects?case=${x.id}`}>{x.code} ({fmtNum(x.qty)})</Link>)}</>}</Notice>}
      {batch.state !== 'approved' && (can('qc_record') || can('qc_approve')) && (
        <div className="space-y-2 border-t border-ink-100 pt-3">
          <Field label="Nhận xét duyệt / lý do trả lại, bỏ lô"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <div className="flex flex-wrap gap-2">
            {editable && <Button type="button" variant="secondary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>Lưu nháp</Button>}
            {editable && <Button type="button" loading={submit.isPending} onClick={() => submit.mutate()}><Send className="h-4 w-4" />Gửi duyệt</Button>}
            {batch.state === 'submitted' && can('qc_approve') && <>
              <Button type="button" loading={approve.isPending} onClick={() => ask({ title: 'Duyệt kết quả QC?', confirmLabel: 'Duyệt kết quả', body: <>Lô <b>{batch.code}</b> sau khi duyệt sẽ <b>không sửa được nữa</b>. Sản phẩm không đạt được mở hồ sơ hàng lỗi.<br />{stockIn?.enabled ? <>Số lượng <b>đạt ({fmtNum(acceptedNow)})</b> sẽ được nhập vào kho <b>{stockIn.warehouse_name}</b>. Dòng nhập kho đã ghi không tự hủy được.</> : <>Duyệt không thay đổi tồn kho (thiết lập “Nhập kho khi duyệt QC” đang tắt).</>}</>, onConfirm: () => approve.mutate() })}><Check className="h-4 w-4" />Duyệt kết quả QC</Button>
              <Button type="button" variant="secondary" disabled={reason.trim().length < 3} loading={back.isPending} onClick={() => back.mutate()}>Trả lại</Button></>}
            <Button type="button" variant="ghost" disabled={reason.trim().length < 3} loading={discard.isPending} onClick={() => ask({ title: 'Bỏ lô chưa duyệt?', confirmLabel: 'Bỏ lô', variant: 'danger', body: <>Bỏ lô <b>{batch.code}</b> cùng kết quả đang nhập. Lý do: {reason}</>, onConfirm: () => discard.mutate() })}>Bỏ lô chưa duyệt</Button>
          </div>
        </div>
      )}
      <ErrorBox error={save.error ?? approve.error ?? back.error ?? discard.error ?? attach.error} />
      <History rows={batch.history} />
      {askDialog}
    </div>
  )
}

function OverrideFields({ value, evidence, onChange }: { value: { reason: string; evidence_id: string } | null; evidence: { id: string; name: string }[]; onChange: (v: { reason: string; evidence_id: string } | null) => void }) {
  return (
    <div className="mt-1 space-y-1 rounded-lg bg-amber-50 p-2 text-xs">
      <label className="flex items-center gap-1"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked ? { reason: '', evidence_id: '' } : null)} />Override "không đạt" (kết quả gốc vẫn được lưu)</label>
      {value && <>
        <input aria-label="Lý do override" placeholder="Lý do (bắt buộc)" value={value.reason} onChange={(e) => onChange({ ...value, reason: e.target.value })} />
        <select aria-label="Bằng chứng override" value={value.evidence_id} onChange={(e) => onChange({ ...value, evidence_id: e.target.value })}><option value="">Chọn ảnh / bằng chứng đã tải</option>{evidence.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>
      </>}
    </div>
  )
}

/** Lot-level totals split over the sources in their frozen physical order; the proposal is previewed before saving. */
function LotHelper({ batch, criteria, onApply }: { batch: BatchDetail; criteria?: Criteria; onApply: (lines: QcLine[]) => void }) {
  const [t, setT] = useState({ accept: '', rework: '', reject: '', rework_code: '', reject_code: '' })
  const run = useMutation({
    mutationFn: () => post<{ lines: (QcLine & { receipt_number: string; order_code: string })[] }>('/production/qc-batches/allocate-preview', {
      source_ids: batch.sources.map((s) => s.id),
      totals: (['accept', 'rework', 'reject'] as const).filter((k) => num(t[k]) > 0).map((k) => ({ disposition: k, qty: num(t[k]), defect_codes: k === 'accept' ? [] : [k === 'rework' ? t.rework_code : t.reject_code].filter(Boolean) })),
    }),
  })
  const code = (k: 'rework_code' | 'reject_code') => <select aria-label={k === 'rework_code' ? 'Mã lỗi cần sửa' : 'Mã lỗi loại'} value={t[k]} onChange={(e) => setT({ ...t, [k]: e.target.value })}><option value="">Mã lỗi…</option>{criteria?.defect_codes.filter((x) => x.active).map((x) => <option key={x.code} value={x.code}>{x.name}</option>)}</select>
  return (
    <div className="space-y-2 rounded-lg border border-dashed border-ink-300 p-3">
      <b>Nhập tổng cả lô rồi chia theo thứ tự nhận (đạt trước, rồi sửa, rồi loại)</b>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <Field label="Tổng đạt"><input className="num text-right" inputMode="numeric" value={t.accept} onChange={(e) => setT({ ...t, accept: e.target.value })} /></Field>
        <div><Field label="Tổng cần sửa"><input className="num text-right" inputMode="numeric" value={t.rework} onChange={(e) => setT({ ...t, rework: e.target.value })} /></Field>{code('rework_code')}</div>
        <div><Field label="Tổng loại"><input className="num text-right" inputMode="numeric" value={t.reject} onChange={(e) => setT({ ...t, reject: e.target.value })} /></Field>{code('reject_code')}</div>
      </div>
      <Button type="button" size="sm" variant="secondary" loading={run.isPending} onClick={() => run.mutate()}>Xem trước cách chia</Button>
      {run.data && <>
        <Table head={[{ label: 'Nguồn' }, { label: 'Thực kiểm', right: true }, { label: 'Phân loại' }]}>{run.data.lines.map((l) => <tr key={l.source_id}><Td>{l.receipt_number} · {l.order_code}</Td><Td right>{fmtNum(l.checked_qty)}</Td><Td>{l.dispositions.map((d) => `${DISPOSITION_LABEL[d.disposition]} ${d.qty}`).join(' · ')}</Td></tr>)}</Table>
        <Button type="button" size="sm" onClick={() => onApply(run.data!.lines.map(({ source_id, checked_qty, dispositions }) => ({ source_id, checked_qty, dispositions })))}>Dùng cách chia này</Button>
      </>}
      <ErrorBox error={run.error} />
    </div>
  )
}

interface Verdict { n: number; complete: boolean; pass: boolean; off: string[] }

/** The measured pieces compared with the locked sample: how many pass, how many are out of tolerance and on which point. */
function MeasureSummary({ batch, editable, verdicts, ok, bad, incomplete, code, codeName, onApply }:
  { batch: BatchDetail; editable: boolean; verdicts: Verdict[]; ok: number; bad: number; incomplete: number; code: string; codeName: string; onApply: (lines: QcLine[]) => void }) {
  const run = useMutation({
    mutationFn: () => post<{ lines: QcLine[] }>('/production/qc-batches/allocate-preview', {
      source_ids: batch.sources.map((s) => s.id),
      totals: [...(ok ? [{ disposition: 'accept', qty: ok, defect_codes: [] }] : []), ...(bad ? [{ disposition: 'rework', qty: bad, defect_codes: code ? [code] : [] }] : [])],
    }),
    onSuccess: (r) => onApply(r.lines.map(({ source_id, checked_qty, dispositions }) => ({ source_id, checked_qty, dispositions }))),
  })
  const byPoint = new Map<string, number>()
  verdicts.forEach((v) => v.off.forEach((n) => byPoint.set(n, (byPoint.get(n) ?? 0) + 1)))
  const done = ok + bad
  return (
    <section className="space-y-2 rounded-lg border border-brand-200 bg-brand-50/40 p-3">
      <h4 className="font-semibold">Đối chiếu với mẫu chuẩn {batch.standard.label}</h4>
      {verdicts.length === 0 ? <p className="text-ink-500">Nhập số đo của từng sản phẩm ở phần “Đo thông số” bên trên. Hệ thống so từng số với khoảng chuẩn − dung sai của mẫu rồi tính ra bao nhiêu sản phẩm đạt, bao nhiêu lỗi.</p> : (
        <>
          <div className="flex flex-wrap gap-2"><Badge tone="gray" icon={false}>Đã đo đủ {fmtNum(done)} sản phẩm</Badge><Badge tone="green">Đạt {fmtNum(ok)}</Badge><Badge tone={bad ? 'red' : 'gray'}>Lỗi lệch số đo {fmtNum(bad)}</Badge>{incomplete > 0 && <Badge tone="amber">Chưa đủ số đo {fmtNum(incomplete)}</Badge>}</div>
          {bad > 0 && <p className="text-[13px]">Lệch ở: {[...byPoint].map(([n, k]) => `${n} (${k})`).join(', ')}. Sản phẩm: {verdicts.filter((v) => v.complete && !v.pass).map((v) => `#${v.n}`).join(', ')}.</p>}
          {incomplete > 0 && <p className="text-[13px] text-amber-800">Sản phẩm {verdicts.filter((v) => !v.complete).map((v) => `#${v.n}`).join(', ')} mới đo một phần nên chưa được tính.</p>}
          {editable && (
            <div className="flex flex-wrap items-center gap-2">
              <Button type="button" size="sm" disabled={!done} loading={run.isPending} onClick={() => run.mutate()}>Dùng kết quả này làm số thực kiểm: {fmtNum(done)} (đạt {fmtNum(ok)}, lỗi {fmtNum(bad)})</Button>
              {bad > 0 && <span className="text-xs text-ink-500">Lỗi được ghi là “Cần sửa” với mã “{codeName}”; đổi sang “Loại” hoặc thêm lỗi ngoại quan ở phần phân loại bên trên.</span>}
            </div>
          )}
          <p className="text-xs text-ink-500">Chỉ tính các sản phẩm đã đo thật; hệ thống không suy ra cả lô từ vài sản phẩm. Muốn kiểm hết lô, đo đủ từng sản phẩm hoặc nhập tay số thực kiểm ở trên.</p>
          <ErrorBox error={run.error} />
        </>
      )}
    </section>
  )
}
