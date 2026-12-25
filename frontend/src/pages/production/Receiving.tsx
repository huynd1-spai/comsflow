// "Nhận đơn hàng sản xuất": the receiving flow, entered like the paper slip. Header + code/colour/size grid -> FIFO preview -> a person
// checks -> confirm. It reuses the existing calculator; receiving never changes stock and never means "passed QC".
import { useMutation, useQuery } from '@tanstack/react-query'
import { Calculator, X } from 'lucide-react'
import { useMemo, useState, type KeyboardEvent } from 'react'
import { Link } from 'react-router-dom'
import type { AllocationPlan, DraftDetail, DraftSummary, ForecastTable, IncomingForm, Order } from '../../components/production-model'
import { ReceivingSheet, blankLine, toIncomingRows, type ColorAlias, type SheetLine } from '../../components/production-receiving-sheet'
import { ShortagePanel } from '../../components/production-shortage'
import { ReadOnlyNotice, today, usePermissions } from '../../components/production-parts'
import { useRefresh } from '../../components/production-quality-parts'
import { SlipPhotos } from '../../components/production-slip-photos'
import { SlipReader, linesFromReading, type SlipReading } from '../../components/production-slip-reader'
import { Badge, Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get, post, upload } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'


export default function ProductionReceiving() {
  const perms = usePermissions()
  const refresh = useRefresh()
  const catalogue = useQuery({ queryKey: ['production', 'forecast'], queryFn: () => get<ForecastTable>('/production/forecast') })
  const orders = useQuery({ queryKey: ['production', 'orders'], queryFn: () => get<Order[]>('/production/orders') })
  const recent = useQuery({ queryKey: ['production', 'slips'], queryFn: () => get<DraftSummary[]>('/production/incoming'), enabled: perms.receive })
  const aliases = useQuery({ queryKey: ['production', 'aliases'], queryFn: () => get<ColorAlias[]>('/production/color-aliases') })
  const emptyForm = (supplier = ''): IncomingForm => ({ date: today(), note: '', supplier, include_drafts: false, include_paused: false, rows: [], slip_no: '', inspectors: [], checked_at: '' })
  const [form, setForm] = useState<IncomingForm>(() => emptyForm())
  const [lines, setLines] = useState<SheetLine[]>(() => [blankLine(), blankLine(), blankLine()])
  const [split, setSplit] = useState<Record<string, boolean>>({})
  const [doneOrders, setDoneOrders] = useState<{ ids: string[]; date: string } | null>(null)
  const [nameDraft, setNameDraft] = useState('')
  const [draft, setDraft] = useState<{ id: string; version: number } | null>(null)
  const [photos, setPhotos] = useState<File[]>([])
  const [plan, setPlan] = useState<AllocationPlan | null>(null)
  const [checked, setChecked] = useState(false)
  const [acceptUnmatched, setAcceptUnmatched] = useState(false)
  const [done, setDone] = useState<DraftDetail['result']>(null)

  const live = useMemo(() => (orders.data ?? []).filter((o) => !o.deleted_at && !o.cancelled && !o.closure && (!form.supplier || o.supplier === form.supplier)), [orders.data, form.supplier])
  const suppliers = [...new Set((orders.data ?? []).filter((o) => !o.deleted_at).map((o) => o.supplier))].sort()
  const items = useMemo(() => catalogue.data?.items ?? [], [catalogue.data])
  const change = (patch: Partial<IncomingForm>) => { setForm((f) => ({ ...f, ...patch })); setPlan(null); setChecked(false); setDone(null); setDoneOrders(null) }
  const editLines = (next: SheetLine[]) => { setLines(next); setPlan(null); setChecked(false); setDone(null); setDoneOrders(null) }
  // photos travel with the draft, so a different set needs a new draft at the next preview
  const changePhotos = (next: File[]) => { setPhotos(next); setDraft(null); setPlan(null); setChecked(false); setDone(null); setDoneOrders(null) }
  /** Header fields the reading did not find keep what was there. */
  const applyReading = (r: SlipReading) => {
    const known = suppliers.find((s) => s.toLocaleLowerCase('vi') === r.supplier.toLocaleLowerCase('vi'))
    change({
      supplier: known ?? (r.supplier || form.supplier), slip_no: r.slip_no || form.slip_no, date: r.receipt_date || form.date,
      checked_at: r.checked_at || form.checked_at, inspectors: r.inspectors.length ? r.inspectors : form.inspectors, note: r.note || form.note,
    })
    setLines(linesFromReading(r)); setSplit({})
  }
  const rows = useMemo(() => toIncomingRows(lines, items, aliases.data ?? [], split), [lines, items, aliases.data, split])
  /** What is sent: header fields only when filled (so a plain slip looks like before), line notes joined into the slip note. */
  const filled = (): IncomingForm => {
    const lineNotes = lines.filter((l) => l.note.trim() && l.sku.trim()).map((l) => `${l.sku.trim()} ${l.color.trim()}: ${l.note.trim()}`)
    const { slip_no, inspectors, checked_at, ...rest } = form
    return {
      ...rest, rows, note: [form.note.trim(), ...lineNotes].filter(Boolean).join(' | ').slice(0, 1000),
      ...(slip_no?.trim() ? { slip_no: slip_no.trim() } : {}), ...(inspectors?.length ? { inspectors } : {}), ...(checked_at ? { checked_at } : {}),
    }
  }
  const addName = () => { const n = nameDraft.trim(); if (n && !(form.inspectors ?? []).some((x) => x.toLowerCase() === n.toLowerCase()) && (form.inspectors ?? []).length < 10) change({ inspectors: [...(form.inspectors ?? []), n.slice(0, 80)] }); setNameDraft('') }
  const nameKey = (e: KeyboardEvent<HTMLInputElement>) => { if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); addName() } else if (e.key === 'Backspace' && !nameDraft && form.inspectors?.length) change({ inspectors: form.inspectors.slice(0, -1) }) }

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
    onSuccess: (r) => { setDone(r); setDoneOrders({ ids: r.receipts.map((x) => x.order_id), date: form.date }); setPlan(null); setDraft(null); setPhotos([]); setForm(emptyForm(form.supplier)); setLines([blankLine(), blankLine(), blankLine()]); setSplit({}); refresh() },
  })
  const blocked = plan?.unallocated.some((u) => !u.can_record_unmatched) ?? false

  return (
    <>
      <PageHeader title="Nhận đơn hàng sản xuất" subtitle="Nhập đúng như phiếu kiểm kê giấy: đầu phiếu, rồi mỗi dòng một mã và màu theo size. Xem phân bổ theo lệnh cũ trước, rồi xác nhận. Nhận hàng không tăng tồn và chưa phải đạt QC." />
      <div className="space-y-6">
        <ReadOnlyNotice need="receive" />
        {done && (
          <Notice tone="success">Đã ghi nhận {fmtNum(done.received)} sản phẩm ({fmtNum(done.matched_received)} vào lệnh, {fmtNum(done.unmatched_received)} chưa đối chiếu).{' '}
            {done.receipts.map((r) => <Link key={r.order_id} className="mr-2 underline" to={`/production/orders?order=${r.order_id}`}>{r.code} · {r.number} ({fmtNum(r.received)})</Link>)}
            Bước tiếp theo: <Link className="underline" to="/production/qc">Kiểm soát chất lượng</Link>.</Notice>
        )}
        {doneOrders && orders.data && <ShortagePanel orders={orders.data.filter((o) => doneOrders.ids.includes(o.id))} receivedAt={doneOrders.date} />}
        {perms.receive && (
          <Card title="1. Phiếu kiểm kê hàng hóa về kho" description="Các ô giống phiếu giấy. Bao số bỏ trống nghĩa là cùng bao với dòng trên.">
            {catalogue.isLoading && <Spinner />}
            <ErrorBox error={catalogue.error ?? orders.error} />
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                <Field label="Nhà cung cấp" hint="Bắt buộc khi SKU đang chờ ở nhiều xưởng hoặc có hàng chưa đối chiếu.">
                  <input list="rcv-suppliers" value={form.supplier} onChange={(e) => change({ supplier: e.target.value })} placeholder="Tên xưởng" /></Field>
                <Field label="Phiếu số" hint="Số ghi trên phiếu giấy (nếu có)."><input value={form.slip_no ?? ''} maxLength={60} onChange={(e) => change({ slip_no: e.target.value })} /></Field>
                <Field label="Ngày nhập hàng" hint="Ghi lùi ngày cần quyền duyệt ngoại lệ."><input type="date" max={today()} value={form.date} onChange={(e) => change({ date: e.target.value })} /></Field>
                <Field label="Thời gian kiểm hàng" hint="Giờ Việt Nam."><input type="datetime-local" value={form.checked_at ?? ''} onChange={(e) => change({ checked_at: e.target.value })} /></Field>
                <Field label="Người kiểm hàng" hint="Gõ tên rồi bấm Enter hoặc dấu phẩy. Tối đa 10 người." className="xl:col-span-2">
                  <div className="flex min-h-10 flex-wrap items-center gap-1.5 rounded-lg border border-ink-200 bg-white px-2 py-1 focus-within:border-brand-600 focus-within:ring-3 focus-within:ring-brand-500/20">
                    {(form.inspectors ?? []).map((n) => (
                      <span key={n} className="inline-flex items-center gap-1 rounded-md bg-brand-50 py-0.5 pl-2 pr-1 text-[13px] font-medium text-brand-700">{n}
                        <button type="button" aria-label={`Bỏ ${n}`} className="grid h-5 w-5 place-items-center rounded hover:bg-brand-100" onClick={() => change({ inspectors: (form.inspectors ?? []).filter((x) => x !== n) })}><X className="h-3 w-3" aria-hidden /></button></span>
                    ))}
                    <input className="!min-h-8 min-w-32 flex-1 !border-0 !p-1 !ring-0" aria-label="Thêm người kiểm hàng" value={nameDraft} onChange={(e) => setNameDraft(e.target.value)} onKeyDown={nameKey} onBlur={addName} />
                  </div>
                </Field>
                <Field label="Ghi chú" className="sm:col-span-2 xl:col-span-3"><input value={form.note} maxLength={600} onChange={(e) => change({ note: e.target.value })} /></Field>
              </div>
              <datalist id="rcv-suppliers">{suppliers.map((s) => <option key={s} value={s} />)}</datalist>
              <ReceivingSheet lines={lines} onChange={editLines} items={items} aliases={aliases.data ?? []} orders={live} />
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.include_drafts} onChange={(e) => change({ include_drafts: e.target.checked })} />Tính cả lệnh Nháp</label>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.include_paused} onChange={(e) => change({ include_paused: e.target.checked })} />Tính cả lệnh Tạm dừng</label>
              </div>
              <SlipPhotos files={photos} onChange={changePhotos} />
              <SlipReader photos={photos} hasData={lines.some((l) => l.sku.trim() || l.color.trim() || Object.values(l.qty).some(Boolean))} onRead={applyReading} />
              <Button type="button" disabled={!rows.length} loading={preview.isPending} onClick={() => preview.mutate()}><Calculator className="h-4 w-4" />Xem trước cộng dồn ({rows.reduce((n, r) => n + (r.qty ?? 0), 0)} sản phẩm)</Button>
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
                  {u.reason.includes('chuẩn mẫu khác nhau') && <div className="mt-1"><Button type="button" size="sm" variant="secondary" onClick={() => { setSplit((c) => ({ ...c, [u.row_id]: true })); setPlan(null); setChecked(false) }}>Tôi xác nhận: chia FIFO và tách lô QC theo từng chuẩn</Button> (sau đó xem trước lại)</div>}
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
