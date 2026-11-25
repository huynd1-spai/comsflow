import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CheckCheck, Plus, Save, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Field, Modal, Notice } from './ui'
import { AgeBadge, StatusBadge, useReturnsConfig } from './returns-parts'
import { channelLabel, errText, fmtDateTime, SOURCE_NAME, type ReturnCase, type ReturnItem } from './returns-model'
import { api, post, put } from '../lib/api'
import { fmtDate } from '../lib/format'

interface Row { id: number; qty_received: number; qty_good: number; qty_damaged: number; qty_missing: number; condition_id: number | null; note: string }
const toRow = (i: ReturnItem): Row => ({ id: i.id, qty_received: i.qty_received, qty_good: i.qty_good, qty_damaged: i.qty_damaged, qty_missing: i.qty_missing, condition_id: i.condition_id, note: i.note })
const num = (v: string): number => Math.max(0, Math.floor(Number(v) || 0))

/** Per-case inspection bench. The draft lives in local state and is re-seeded whenever the server version changes. */
export function InspectionEditor({ c, canWrite, onChanged }: { c: ReturnCase; canWrite: boolean; onChanged: () => void }) {
  const cfg = useReturnsConfig()
  const qc = useQueryClient()
  const editable = canWrite && (c.status === 'received' || c.status === 'inspecting')
  const [seed, setSeed] = useState(`${c.id}:${c.version}`)
  const [rows, setRows] = useState<Row[]>(() => c.items.map(toRow))
  const [note, setNote] = useState(c.note)
  const [reasonId, setReasonId] = useState<string>(c.reason_id ? String(c.reason_id) : '')
  const [adding, setAdding] = useState(false)
  const [newItem, setNewItem] = useState({ product_code: '', variation: '' })
  const [msg, setMsg] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null)
  const key = `${c.id}:${c.version}`
  if (key !== seed) { setSeed(key); setRows(c.items.map(toRow)); setNote(c.note); setReasonId(c.reason_id ? String(c.reason_id) : '') }

  const conds = cfg.data?.conditions.filter((x) => x.active || rows.some((r) => r.condition_id === x.id)) ?? []
  const byId = useMemo(() => new Map(c.items.map((i) => [i.id, i])), [c.items])
  const upd = (id: number, patch: Partial<Row>) => setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...patch } : r)))
  const sumErr = (r: Row) => r.qty_good + r.qty_damaged + r.qty_missing !== r.qty_received
  const payload = () => ({ version: c.version, items: rows, note, reason_id: reasonId ? Number(reasonId) : null, set_reason: true })
  const done = (r: ReturnCase, text: string) => { setMsg({ tone: 'success', text }); void qc.invalidateQueries({ queryKey: ['returns'] }); onChanged(); return r }
  const fail = (e: unknown) => setMsg({ tone: 'danger', text: errText(e) })

  const save = useMutation({ mutationFn: () => put<ReturnCase>(`/returns/cases/${c.id}/inspection`, payload()), onSuccess: (r) => done(r, 'Đã lưu tiến độ kiểm đếm.'), onError: fail })
  const complete = useMutation({ mutationFn: () => post<ReturnCase>(`/returns/cases/${c.id}/inspection/complete`, payload()), onSuccess: (r) => done(r, 'Đã hoàn tất kiểm đếm. Chuyển sang Xử lý hậu mãi để chọn hướng xử lý.'), onError: fail })
  const reopen = useMutation({ mutationFn: () => post<ReturnCase>(`/returns/cases/${c.id}/inspection/reopen`, { version: c.version }), onSuccess: (r) => done(r, 'Đã mở lại kiểm đếm.'), onError: fail })
  const add = useMutation({
    mutationFn: () => api<ReturnCase>('POST', `/returns/cases/${c.id}/items`, { body: { product_code: newItem.product_code, variation: newItem.variation, qty_expected: 0 }, query: { version: c.version } }),
    onSuccess: (r) => { setAdding(false); setNewItem({ product_code: '', variation: '' }); done(r, 'Đã thêm dòng hàng.') }, onError: fail,
  })
  const remove = useMutation({
    mutationFn: (id: number) => api<ReturnCase>('DELETE', `/returns/cases/${c.id}/items/${id}`, { query: { version: c.version } }),
    onSuccess: (r) => done(r, 'Đã xóa dòng hàng.'), onError: fail,
  })
  const busy = save.isPending || complete.isPending || add.isPending || remove.isPending || reopen.isPending
  const okCond = conds.find((x) => x.restockable && x.default_disposition === 'restock') ?? conds.find((x) => x.restockable)

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2"><h2 className="text-lg font-bold">{c.number}</h2><StatusBadge status={c.status} />{c.unmatched && <Badge tone="red">Kiện ngoài dự kiến</Badge>}
              {(c.status === 'received' || c.status === 'inspecting') && <AgeBadge days={c.age_days} />}</div>
            <div className="mt-1 text-sm text-ink-700">Vận đơn <span className="font-mono font-medium">{c.tracking_code || '—'}</span> · Đơn {c.order_number || '—'} · {channelLabel(c.order_channel)} · {c.carrier || 'Chưa rõ ĐVVC'}</div>
            <div className="text-xs text-ink-500">Ngày hoàn {fmtDate(c.return_date)} · Nhận lúc {fmtDateTime(c.received_at)} · Nguồn: {SOURCE_NAME[c.source] ?? c.source}</div>
          </div>
          {c.status !== 'received' && c.status !== 'inspecting' && c.status !== 'expected' && <Link className="text-sm font-medium text-brand-700 hover:underline" to={`/returns/aftercare?case=${c.id}`}>Mở trong Xử lý hậu mãi →</Link>}
        </div>
        {c.status === 'expected' && <div className="mt-3"><Notice tone="warning">Kiện này chưa được nhận. Hãy quét nhận ở màn “Nhận kiện chưa kiểm” trước khi kiểm đếm.</Notice></div>}
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <Field label="Lý do hoàn / hủy">
            <select value={reasonId} disabled={!editable} onChange={(e) => setReasonId(e.target.value)} aria-label="Lý do hoàn">
              <option value="">{c.reason_text ? `Chưa phân loại (file: ${c.reason_text})` : 'Chưa chọn'}</option>
              {cfg.data?.reasons.filter((r) => r.active || String(r.id) === reasonId).map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
            </select>
          </Field>
          <Field label="Ghi chú kiểm đếm (không đính kèm ảnh)">
            <input value={note} disabled={!editable} onChange={(e) => setNote(e.target.value)} placeholder="VD: hộp móp, có biên bản của bưu tá" />
          </Field>
        </div>
      </Card>

      <Card title="Kiểm đếm theo dòng hàng" actions={editable && <Button size="sm" variant="secondary" onClick={() => setAdding(true)}><Plus className="h-4 w-4" />Thêm / tách dòng</Button>} padded={false}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-ink-100 text-xs uppercase tracking-wide text-ink-500">
              <th className="px-3 py-2 text-left">Sản phẩm</th><th className="px-3 py-2 text-right">Dự kiến</th><th className="px-3 py-2 text-right">Thực nhận</th>
              <th className="px-3 py-2 text-right">Tốt</th><th className="px-3 py-2 text-right">Hỏng</th><th className="px-3 py-2 text-right">Thiếu</th>
              <th className="px-3 py-2 text-left">Tình trạng</th><th className="px-3 py-2 text-right">Chênh lệch</th><th className="px-3 py-2" />
            </tr></thead>
            <tbody className="divide-y divide-ink-100">
              {rows.map((r) => {
                const it = byId.get(r.id)
                if (!it) return null
                const phys = r.qty_good + r.qty_damaged
                const variance = phys - it.qty_expected
                return (
                  <tr key={r.id} className={sumErr(r) ? 'bg-rose-50' : ''}>
                    <td className="px-3 py-2"><div className="font-medium">{it.product_code}</div><div className="text-xs text-ink-500">{it.variation || '—'}</div></td>
                    <td className="num px-3 py-2 text-right">{it.qty_expected}</td>
                    {(['qty_received', 'qty_good', 'qty_damaged', 'qty_missing'] as const).map((f) => (
                      <td key={f} className="px-3 py-2 text-right">
                        <input type="number" min={0} inputMode="numeric" className="!w-16 text-right" disabled={!editable} value={r[f]} aria-label={`${it.product_code} ${f}`}
                          onChange={(e) => upd(r.id, { [f]: num(e.target.value) })} onFocus={(e) => e.target.select()} />
                      </td>
                    ))}
                    <td className="px-3 py-2">
                      <select className="!w-40" disabled={!editable} value={r.condition_id ?? ''} aria-label={`Tình trạng ${it.product_code}`} onChange={(e) => upd(r.id, { condition_id: e.target.value ? Number(e.target.value) : null })}>
                        <option value="">— Chọn —</option>{conds.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
                      </select>
                      {sumErr(r) && <div className="mt-1 text-xs text-rose-700">Tốt + hỏng + thiếu = {r.qty_good + r.qty_damaged + r.qty_missing} ≠ thực nhận {r.qty_received}</div>}
                    </td>
                    <td className={`num px-3 py-2 text-right ${variance < 0 ? 'text-rose-600' : variance > 0 ? 'text-amber-700' : 'text-ink-500'}`}>{variance > 0 ? `+${variance}` : variance}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right">
                      {editable && <>
                        <Button size="sm" variant="ghost" title="Đủ hàng, nguyên vẹn" onClick={() => upd(r.id, { qty_received: it.qty_expected, qty_good: it.qty_expected, qty_damaged: 0, qty_missing: 0, condition_id: okCond?.id ?? r.condition_id })}><CheckCheck className="h-4 w-4" />Đủ, tốt</Button>
                        {it.qty_expected === 0 && <Button size="sm" variant="ghost" aria-label="Xóa dòng" onClick={() => remove.mutate(it.id)}><Trash2 className="h-4 w-4" /></Button>}
                      </>}
                    </td>
                  </tr>
                )
              })}
              {!rows.length && <tr><td colSpan={9} className="p-6 text-center text-ink-500">Kiện chưa có dòng hàng. {editable ? 'Bấm “Thêm / tách dòng” để ghi nhận hàng thực tế trong kiện.' : ''}</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="border-t border-ink-100 px-4 py-2 text-xs text-ink-500">Quy tắc: Tốt + Hỏng + Thiếu phải bằng Thực nhận. Chênh lệch = (Tốt + Hỏng) − Dự kiến. Muốn xử lý hàng tốt và hàng hỏng khác nhau, hãy tách thành hai dòng cùng sản phẩm.</div>
      </Card>

      {msg && <Notice tone={msg.tone}>{msg.text}</Notice>}
      {editable && (
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" loading={save.isPending} disabled={busy} onClick={() => { setMsg(null); save.mutate() }}><Save className="h-4 w-4" />Lưu tiến độ</Button>
          <Button loading={complete.isPending} disabled={busy} onClick={() => { setMsg(null); complete.mutate() }}><CheckCheck className="h-4 w-4" />Hoàn tất kiểm đếm</Button>
        </div>
      )}
      {canWrite && c.status === 'inspected' && <Button variant="secondary" loading={reopen.isPending} onClick={() => { setMsg(null); reopen.mutate() }}>Mở lại kiểm đếm</Button>}

      <Modal open={adding} title="Thêm / tách dòng hàng" onClose={() => setAdding(false)}
        footer={<><Button variant="secondary" onClick={() => setAdding(false)}>Hủy</Button><Button loading={add.isPending} disabled={!newItem.product_code.trim()} onClick={() => add.mutate()}>Thêm dòng</Button></>}>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Mã sản phẩm / SKU"><input autoFocus value={newItem.product_code} onChange={(e) => setNewItem({ ...newItem, product_code: e.target.value })} /></Field>
          <Field label="Phân loại" hint="Dòng thêm tại bàn kiểm có số lượng dự kiến = 0."><input value={newItem.variation} onChange={(e) => setNewItem({ ...newItem, variation: e.target.value })} /></Field>
        </div>
      </Modal>
    </div>
  )
}
