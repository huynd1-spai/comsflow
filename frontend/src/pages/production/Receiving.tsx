// "Hàng về (cộng dồn)": the minimal receiving flow. Workshop + SKU / quantity -> FIFO preview -> a person checks ->
// confirm. It reuses the existing calculator; receiving never changes stock and never means "passed QC".
import { useMutation, useQuery } from '@tanstack/react-query'
import { Calculator, Plus, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { SIZES, matches, newId, type AllocationPlan, type DraftDetail, type DraftSummary, type ForecastTable, type IncomingForm, type IncomingRow, type Order, type Size } from '../../components/production-model'
import { ReadOnlyNotice, today, usePermissions } from '../../components/production-parts'
import { PickFiles, useRefresh } from '../../components/production-quality-parts'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get, post, upload } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

const blank = (): IncomingRow => ({ id: newId(), sku: '', color: '', size: 'M', qty: null, bag: '', bag_group: null, line_group: null, variant_id: null, order_id: null, remember: false, mode: 'auto', excess_order_id: null, split_by_standard: false })

export default function ProductionReceiving() {
  const perms = usePermissions()
  const refresh = useRefresh()
  const catalogue = useQuery({ queryKey: ['production', 'forecast'], queryFn: () => get<ForecastTable>('/production/forecast') })
  const orders = useQuery({ queryKey: ['production', 'orders'], queryFn: () => get<Order[]>('/production/orders') })
  const recent = useQuery({ queryKey: ['production', 'slips'], queryFn: () => get<DraftSummary[]>('/production/incoming'), enabled: perms.receive })
  const [form, setForm] = useState<IncomingForm>({ date: today(), note: '', supplier: '', include_drafts: false, include_paused: false, rows: [blank()] })
  const [draft, setDraft] = useState<{ id: string; version: number } | null>(null)
  const [photos, setPhotos] = useState<File[]>([])
  const [plan, setPlan] = useState<AllocationPlan | null>(null)
  const [checked, setChecked] = useState(false)
  const [acceptUnmatched, setAcceptUnmatched] = useState(false)
  const [done, setDone] = useState<DraftDetail['result']>(null)

  const live = useMemo(() => (orders.data ?? []).filter((o) => !o.deleted_at && !o.cancelled && !o.closure && (!form.supplier || o.supplier === form.supplier)), [orders.data, form.supplier])
  const suppliers = [...new Set((orders.data ?? []).filter((o) => !o.deleted_at).map((o) => o.supplier))].sort()
  const items = catalogue.data?.items ?? []
  const change = (patch: Partial<IncomingForm>) => { setForm((f) => ({ ...f, ...patch })); setPlan(null); setChecked(false); setDone(null) }
  const row = (id: string, patch: Partial<IncomingRow>) => change({ rows: form.rows.map((r) => (r.id === id ? { ...r, ...patch } : r)) })
  const filled = () => ({ ...form, rows: form.rows.filter((r) => r.sku && r.color && r.qty !== null) })

  const preview = useMutation({
    mutationFn: async () => {
      let d = draft
      if (!d) {
        const data = new FormData()
        photos.forEach((p) => data.append('images', p))
        const made = await upload<DraftDetail>('/production/incoming', data)
        d = { id: made.id, version: made.version }
        setDraft(d)
      }
      return post<AllocationPlan>(`/production/incoming/${d.id}/allocate`, { version: d.version, form: filled() })
    },
    onSuccess: (p) => { setPlan(p); setChecked(false); setAcceptUnmatched(false) },
  })
  const confirm = useMutation({
    mutationFn: () => post<NonNullable<DraftDetail['result']>>(`/production/incoming/${draft!.id}/confirm`, { version: draft!.version, form: filled(), checked: true, accept_unmatched: acceptUnmatched, preview_id: plan!.id, orders: plan!.orders }),
    onSuccess: (r) => { setDone(r); setPlan(null); setDraft(null); setPhotos([]); setForm({ date: today(), note: '', supplier: form.supplier, include_drafts: false, include_paused: false, rows: [blank()] }); refresh() },
  })
  const blocked = plan?.unallocated.some((u) => !u.can_record_unmatched) ?? false
  const label = (r: IncomingRow) => (r.sku ? `${r.sku} · ${r.color} · ${r.size}` : 'dòng mới')

  return (
    <>
      <PageHeader title="Hàng về (cộng dồn)" subtitle="Chọn xưởng, nhập SKU và số lượng thực về, xem phân bổ theo lệnh cũ trước, rồi xác nhận. Nhận hàng không tăng tồn và chưa phải đạt QC." />
      <div className="space-y-4">
        <ReadOnlyNotice need="receive" />
        {done && (
          <Notice tone="success">Đã ghi nhận {fmtNum(done.received)} sản phẩm ({fmtNum(done.matched_received)} vào lệnh, {fmtNum(done.unmatched_received)} chưa đối chiếu).{' '}
            {done.receipts.map((r) => <Link key={r.order_id} className="mr-2 underline" to={`/production/orders?order=${r.order_id}`}>{r.code} · {r.number} ({fmtNum(r.received)})</Link>)}
            Bước tiếp theo: <Link className="underline" to="/production/qc">QC hàng về</Link>.</Notice>
        )}
        {perms.receive && (
          <Card title="1. Hàng thực về">
            {catalogue.isLoading && <Spinner />}
            <ErrorBox error={catalogue.error ?? orders.error} />
            <div className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Nhà xưởng trả hàng" hint="Bắt buộc khi SKU đang chờ ở nhiều xưởng hoặc có hàng chưa đối chiếu.">
                  <input list="rcv-suppliers" value={form.supplier} onChange={(e) => change({ supplier: e.target.value })} /></Field>
                <Field label="Ngày hàng về" hint="Ghi lùi ngày cần quyền duyệt ngoại lệ."><input type="date" max={today()} value={form.date} onChange={(e) => change({ date: e.target.value })} /></Field>
                <Field label="Ghi chú"><input value={form.note} maxLength={1000} onChange={(e) => change({ note: e.target.value })} /></Field>
              </div>
              <datalist id="rcv-suppliers">{suppliers.map((s) => <option key={s} value={s} />)}</datalist>
              <ul className="space-y-2">
                {form.rows.map((r) => (
                  <ReceiveRow key={r.id} row={r} items={items} orders={live} onChange={(p) => row(r.id, p)}
                    onRemove={form.rows.length > 1 ? () => change({ rows: form.rows.filter((x) => x.id !== r.id) }) : undefined} label={label(r)} />
                ))}
              </ul>
              <div className="flex flex-wrap items-center gap-3">
                <Button type="button" size="sm" variant="secondary" onClick={() => change({ rows: [...form.rows, blank()] })}><Plus className="h-4 w-4" />Thêm dòng</Button>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.include_drafts} onChange={(e) => change({ include_drafts: e.target.checked })} />Tính cả lệnh Nháp</label>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.include_paused} onChange={(e) => change({ include_paused: e.target.checked })} />Tính cả lệnh Tạm dừng</label>
                {!draft && <PickFiles label={photos.length ? `${photos.length} ảnh phiếu đã chọn` : 'Ảnh phiếu giao (tùy chọn)'} onPick={setPhotos} />}
              </div>
              <Button type="button" disabled={!filled().rows.some((r) => (r.qty ?? 0) > 0)} loading={preview.isPending} onClick={() => preview.mutate()}><Calculator className="h-4 w-4" />Xem trước cộng dồn</Button>
              <ErrorBox error={preview.error} />
            </div>
          </Card>
        )}
        {plan && (
          <Card title="2. Kiểm tra phân bổ (chưa ghi gì)">
            <div className="space-y-3 text-sm">
              <p>Nhập {fmtNum(plan.entered)} · phân bổ {fmtNum(plan.allocated)} · chưa phân bổ {fmtNum(plan.remaining)} · giao dư {fmtNum(plan.excess)} · còn chờ sau nhận {fmtNum(plan.pending_after)}.</p>
              {plan.allocations.length > 0 && (
                <Table head={[{ label: 'Lệnh' }, { label: 'SKU' }, { label: 'Chuẩn mẫu' }, { label: 'Còn chờ trước', right: true }, { label: 'Nhận lần này', right: true }, { label: 'Còn chờ sau', right: true }, { label: 'Dư', right: true }]}>
                  {plan.allocations.map((a, i) => <tr key={i}><Td><b>{a.code}</b><div className="text-xs text-ink-500">{a.supplier}</div></Td><Td className="min-w-32">{a.sku} · {a.color} · {a.size}</Td><Td>{a.standard_label ? <Badge tone="green">{a.standard_label}</Badge> : <Badge tone="amber">Chưa có chuẩn: QC treo</Badge>}</Td><Td right>{fmtNum(a.pending_before)}</Td><Td right className="font-semibold">{fmtNum(a.qty)}</Td><Td right>{fmtNum(a.pending_after)}</Td><Td right>{a.excess ? fmtNum(a.excess) : '—'}</Td></tr>)}
                </Table>
              )}
              {plan.unallocated.map((u) => (
                <Notice key={u.row_id} tone={u.can_record_unmatched ? 'warning' : 'danger'}>
                  <b>{u.sku} · {u.color} · {u.size}: {fmtNum(u.qty)} chưa phân bổ.</b> {u.reason}
                  {u.reason.includes('chuẩn mẫu khác nhau') && <div className="mt-1"><Button type="button" size="sm" variant="secondary" onClick={() => row(u.row_id, { split_by_standard: true })}>Tôi xác nhận: chia FIFO và tách lô QC theo từng chuẩn</Button> (sau đó xem trước lại)</div>}
                </Notice>
              ))}
              {plan.remaining > 0 && !blocked && <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={acceptUnmatched} onChange={(e) => setAcceptUnmatched(e.target.checked)} />Ghi phần chưa phân bổ vào sổ "chưa đối chiếu lệnh" (không trừ nợ lệnh nào; cần chọn xưởng)</label>}
              <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={checked} onChange={(e) => setChecked(e.target.checked)} />Tôi đã kiểm tra số lượng thực về và bảng phân bổ</label>
              <Button type="button" disabled={blocked || !checked || (plan.remaining > 0 && !acceptUnmatched)} loading={confirm.isPending} onClick={() => confirm.mutate()}>Xác nhận nhận hàng thực tế</Button>
              <ErrorBox error={confirm.error} />
            </div>
          </Card>
        )}
        {perms.receive && (
          <Card title="Phiếu nhận gần đây của tôi" padded={false}>
            {!recent.data?.filter((d) => d.state === 'confirmed').length ? <div className="p-4"><Empty>Chưa có phiếu đã xác nhận.</Empty></div> : (
              <Table head={[{ label: 'Ngày nhận' }, { label: 'Xưởng' }, { label: 'Số lượng', right: true }, { label: 'Người ghi' }]}>
                {recent.data.filter((d) => d.state === 'confirmed').slice(0, 20).map((d) => <tr key={d.id}><Td>{fmtDate(d.date)}</Td><Td>{d.supplier || '—'}</Td><Td right>{fmtNum(d.received)}</Td><Td>{d.by}</Td></tr>)}
              </Table>
            )}
          </Card>
        )}
        <Notice tone="info">Hàng <b>sửa xong gửi lại</b> không nhập ở đây: mở case tại <Link className="underline" to="/production/defects">Hàng lỗi/hỏng</Link> và dùng "Nhận lại hàng sửa". Hàng <b>mới giao bù</b> cũng thao tác từ case đó. Phiếu theo bao, JSON và ảnh cũ: <Link className="underline" to="/production/legacy">Tra cứu hàng về cũ</Link>.</Notice>
      </div>
    </>
  )
}

function ReceiveRow({ row, items, orders, onChange, onRemove, label }: { row: IncomingRow; items: ForecastTable['items']; orders: Order[]; onChange: (p: Partial<IncomingRow>) => void; onRemove?: () => void; label: string }) {
  const [search, setSearch] = useState('')
  const [free, setFree] = useState(false)
  const found = items.filter((v) => !search || matches(`${v.product_code} ${v.color} ${v.size} ${v.name}`, search)).slice(0, 200)
  const holding = orders.filter((o) => o.lines.some((l) => l.variant_id === row.variant_id))
  const pick = (id: string) => {
    const v = items.find((x) => x.id === Number(id))
    onChange(v ? { variant_id: v.id, sku: v.product_code, color: v.color, size: v.size, order_id: null, excess_order_id: null, split_by_standard: false } : { variant_id: null, sku: '', color: '' })
  }
  return (
    <li className="space-y-2 rounded-lg border border-ink-100 p-3">
      <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_6rem_auto] sm:items-end">
        {!free ? <>
          <Field label="Tìm SKU"><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="mã, màu, size" /></Field>
          <Field label="Mã · màu · size"><select value={row.variant_id ?? ''} onChange={(e) => pick(e.target.value)}><option value="">Chọn SKU ({found.length})</option>{found.map((v) => <option key={v.id} value={v.id}>{v.product_code} · {v.color} · {v.size}</option>)}</select></Field>
        </> : <>
          <Field label="Mã (như trên phiếu)"><input value={row.sku} onChange={(e) => onChange({ sku: e.target.value })} /></Field>
          <div className="grid grid-cols-[minmax(0,1fr)_5rem] gap-2"><Field label="Màu (giữ nguyên mô tả nguồn)"><input value={row.color} onChange={(e) => onChange({ color: e.target.value })} /></Field>
            <Field label="Size"><select value={row.size} onChange={(e) => onChange({ size: e.target.value as Size })}>{SIZES.map((s) => <option key={s}>{s}</option>)}</select></Field></div>
        </>}
        <Field label="Số lượng"><input className="num text-right" inputMode="numeric" aria-label={`Số lượng ${label}`} value={row.qty ?? ''} onChange={(e) => onChange({ qty: e.target.value.trim() === '' ? null : Math.max(0, Math.round(Number(e.target.value) || 0)) })} /></Field>
        {onRemove ? <Button type="button" size="sm" variant="ghost" aria-label={`Bỏ ${label}`} onClick={onRemove}><Trash2 className="h-4 w-4 text-rose-600" /></Button> : <span />}
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-1"><input type="checkbox" checked={free} onChange={(e) => { setFree(e.target.checked); onChange({ variant_id: null, sku: '', color: '', mode: e.target.checked ? 'unmatched' : 'auto', order_id: null }) }} />Chưa rõ SKU / màu</label>
        <select className="!w-56" aria-label={`Cách phân bổ ${label}`} value={row.mode} disabled={free} onChange={(e) => onChange({ mode: e.target.value as IncomingRow['mode'], order_id: null, excess_order_id: null })}>
          <option value="auto">Tự động: lệnh cũ nhận trước</option><option value="manual">Chọn lệnh nhận</option><option value="unmatched">Chưa đối chiếu lệnh</option></select>
        {row.mode === 'manual' && <select className="!w-56" aria-label={`Lệnh nhận ${label}`} value={row.order_id ?? ''} onChange={(e) => onChange({ order_id: e.target.value || null })}><option value="">Chọn lệnh</option>{holding.map((o) => <option key={o.id} value={o.id}>{o.code} · {o.supplier}</option>)}</select>}
        {row.mode === 'auto' && holding.length > 0 && <select className="!w-56" aria-label={`Lệnh nhận phần dư ${label}`} value={row.excess_order_id ?? ''} onChange={(e) => onChange({ excess_order_id: e.target.value || null })}><option value="">Phần dư: chưa chỉ định</option>{holding.map((o) => <option key={o.id} value={o.id}>Phần dư vào {o.code}</option>)}</select>}
        {row.split_by_standard && <Badge tone="brand">Đã xác nhận tách lô theo chuẩn</Badge>}
      </div>
    </li>
  )
}
