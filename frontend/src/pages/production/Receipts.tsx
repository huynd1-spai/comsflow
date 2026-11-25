import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, PackageCheck, ScanLine } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { OrderStatusBadge, ReadOnlyNotice, today, toInt, useCanWrite, useLookups } from '../../components/production-parts'
import { fmtDateTime, type CostSuggestions, type OrderList, type ProductionOrder, type Receipt } from '../../components/production-model'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { ApiError, get, post } from '../../lib/api'
import { fmtNum, fmtPct, fmtVnd } from '../../lib/format'

function beep(ok: boolean) {
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
    const ctx = new Ctx(); const o = ctx.createOscillator(); const g = ctx.createGain()
    o.frequency.value = ok ? 880 : 220; g.gain.value = 0.08; o.connect(g); g.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + (ok ? 0.08 : 0.25))
    window.setTimeout(() => void ctx.close(), 400)
  } catch { /* audio not available */ }
}
const newKey = () => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(16).slice(2)}`)

interface RowState { qty: string; rej: string; note: string }

export default function ProductionReceipts() {
  const qc = useQueryClient()
  const canWrite = useCanWrite()
  const lk = useLookups()
  const [params, setParams] = useSearchParams()
  const [orderId, setOrderId] = useState(params.get('order') ?? '')
  const [rows, setRows] = useState<Record<number, RowState>>({})
  const [receivedOn, setReceivedOn] = useState(today())
  const [note, setNote] = useState('')
  const [scan, setScan] = useState('')
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null)
  const [recent, setRecent] = useState<string[]>([])
  const [clientKey, setClientKey] = useState(newKey)
  const [voiding, setVoiding] = useState<Receipt | null>(null)
  const [voidReason, setVoidReason] = useState('')
  const scanRef = useRef<HTMLInputElement>(null)

  const open = useQuery({ queryKey: ['production', 'orders', 'receivable'], queryFn: () => get<OrderList>('/production/orders', { status: 'issued,in_production,partially_received' }) })
  const order = useQuery({ queryKey: ['production', 'order', orderId], queryFn: () => get<ProductionOrder>(`/production/orders/${orderId}`), enabled: !!orderId })
  const receipts = useQuery({ queryKey: ['production', 'receipts'], queryFn: () => get<Receipt[]>('/production/receipts', { limit: 100 }) })
  const costs = useQuery({ queryKey: ['production', 'cost-suggestions'], queryFn: () => get<CostSuggestions>('/production/cost-suggestions') })
  const tol = lk.data?.params.receipt_tolerance_pct ?? 5
  const o = order.data

  useEffect(() => { setRows({}); setClientKey(newKey()) }, [orderId])
  useEffect(() => { if (o && o.can_receive) scanRef.current?.focus() }, [o])

  const get_ = (id: number): RowState => rows[id] ?? { qty: '', rej: '', note: '' }
  const patch = (id: number, p: Partial<RowState>) => setRows((r) => ({ ...r, [id]: { ...get_(id), ...p } }))

  const lines = useMemo(() => (o?.lines ?? []).map((l) => {
    const st = rows[l.id] ?? { qty: '', rej: '', note: '' }
    const q = st.qty.trim() === '' ? 0 : toInt(st.qty)
    const j = st.rej.trim() === '' ? 0 : toInt(st.rej)
    const total = l.qty_received + (Number.isFinite(q) ? q : 0)
    const limit = l.qty_ordered + Math.floor(l.qty_ordered * tol / 100 + 1e-9)
    return { l, st, q, j, total, limit, invalid: !Number.isFinite(q) || q < 0 || !Number.isFinite(j) || j < 0, exceeds: total > limit, over: total > l.qty_ordered && total <= limit }
  }), [o, rows, tol])
  const filled = lines.filter((x) => x.q > 0 || x.j > 0)

  const post_ = useMutation({
    mutationFn: () => post<Receipt>('/production/receipts', {
      production_order_id: o!.id, client_key: clientKey, received_at: receivedOn === today() ? undefined : `${receivedOn}T12:00:00`, note,
      lines: filled.map((x) => ({ order_line_id: x.l.id, product_code: x.l.product_code, qty_received: x.q, qty_rejected: x.j, note: x.st.note })),
    }),
    onSuccess: (r) => {
      beep(true); setFeedback({ ok: true, text: `Đã ghi nhận phiếu ${r.number}: nhập ${fmtNum(r.qty_received)} cái vào kho${r.qty_rejected ? `, ${fmtNum(r.qty_rejected)} cái lỗi không nhập` : ''}.` })
      setRecent((x) => [`${r.number} · ${o!.number} · ${fmtNum(r.qty_received)} cái`, ...x].slice(0, 5))
      setRows({}); setNote(''); setClientKey(newKey()); void qc.invalidateQueries({ queryKey: ['production'] }); scanRef.current?.focus()
    },
    onError: (e) => { beep(false); setFeedback({ ok: false, text: e instanceof ApiError ? e.message : 'Không ghi nhận được.' }); if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  const voidMut = useMutation({
    mutationFn: (r: Receipt) => post<Receipt>(`/production/receipts/${r.id}/void`, { reason: voidReason.trim() }),
    onSuccess: (r) => { setVoiding(null); setVoidReason(''); setFeedback({ ok: true, text: `Đã hủy phiếu ${r.number}: tồn kho được trừ lại bằng bút toán đảo, phiếu gốc vẫn lưu.` }); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })

  function onScan(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key !== 'Enter') return
    e.preventDefault()
    const code = scan.trim().toUpperCase()
    setScan('')
    if (!code) { if (filled.length) post_.mutate(); return }  // an empty Enter submits the receipt
    const hit = lines.find((x) => x.l.product_code === code)
    if (!hit) { beep(false); setFeedback({ ok: false, text: `${code} không thuộc lệnh ${o?.number}.` }); return }
    const next = (Number.isFinite(hit.q) ? hit.q : 0) + 1
    patch(hit.l.id, { qty: String(next) })
    beep(true); setFeedback({ ok: true, text: `${code}: nhận lần này ${next} (đã nhận trước đó ${hit.l.qty_received} / đặt ${hit.l.qty_ordered}).` })
  }

  function submit(e: React.FormEvent) {
    e.preventDefault()
    setFeedback(null)
    if (!o || filled.length === 0) { beep(false); setFeedback({ ok: false, text: 'Nhập số lượng nhận ít nhất một dòng.' }); return }
    const bad = lines.find((x) => x.invalid || x.exceeds || (x.over && !x.st.note.trim()))
    if (bad) { beep(false); setFeedback({ ok: false, text: bad.exceeds ? `${bad.l.product_code}: vượt đặt + dung sai ${tol}% (tối đa ${bad.limit}).` : bad.over && !bad.invalid ? `${bad.l.product_code}: nhận vượt số lượng đặt, cần ghi chú lý do.` : `${bad.l.product_code}: số lượng không hợp lệ.` }); return }
    post_.mutate()
  }

  const list = receipts.data ?? []
  return (
    <>
      <PageHeader title="Nhập hàng về" subtitle="Ghi nhận hàng từ nhà cung cấp về kho: cập nhật lệnh sản xuất và sổ tồn kho. Phiếu đã ghi nhận không sửa được, chỉ hủy bằng bút toán đảo." />
      <div className="space-y-5">
        <ReadOnlyNotice />
        {feedback && <div role="status" aria-live="polite" className={`rounded-xl border-2 p-4 text-base font-semibold ${feedback.ok ? 'border-emerald-300 bg-emerald-50 text-emerald-800' : 'border-rose-300 bg-rose-50 text-rose-800'}`}>{feedback.text}</div>}

        {canWrite && (
          <Card title="Ghi nhận phiếu nhập từ lệnh sản xuất">
            <div className="space-y-4">
              <Field label="Lệnh sản xuất đang chờ hàng">
                <select value={orderId} onChange={(e) => { setOrderId(e.target.value); setFeedback(null); setParams(e.target.value ? { order: e.target.value } : {}) }}>
                  <option value="">— Chọn lệnh —</option>
                  {open.data?.items.map((x) => <option key={x.id} value={x.id}>{x.number} · {x.supplier_name ?? 'chưa có NCC'} · {x.lines.map((l) => l.product_code).join(', ')}</option>)}
                </select>
              </Field>
              {open.data && open.data.items.length === 0 && <Empty>Không có lệnh nào chờ nhận hàng. Phát hành lệnh ở trang Lệnh sản xuất trước.</Empty>}
              {order.isLoading && !!orderId && <Spinner />}
              <ErrorBox error={order.error} />
              {o && !o.can_receive && <Notice tone="warning">Lệnh {o.number} đang ở trạng thái "{o.status_label}", không nhận thêm hàng được.</Notice>}
              {o && o.can_receive && (
                <form onSubmit={submit} className="space-y-4" noValidate>
                  <div className="flex flex-wrap items-center gap-2 text-sm"><b>{o.number}</b><OrderStatusBadge status={o.status} /><span className="text-ink-500">{o.supplier_name} → {o.warehouse_name ?? 'chưa chọn kho'}</span></div>
                  <label className="field block max-w-md"><span><ScanLine className="mr-1 inline h-3.5 w-3.5" />Quét / nhập mã sản phẩm rồi Enter (+1 mỗi lần; Enter trống = ghi nhận phiếu)</span>
                    <input ref={scanRef} value={scan} onChange={(e) => setScan(e.target.value)} onKeyDown={onScan} autoComplete="off" placeholder="VD: MIU88" aria-label="Quét mã sản phẩm" /></label>
                  <Table head={[{ label: 'Sản phẩm' }, { label: 'Đặt', right: true }, { label: 'Đã nhận', right: true }, { label: 'Còn lại', right: true }, { label: 'Nhận lần này', right: true }, { label: 'Lỗi (không nhập)', right: true }, { label: 'Ghi chú' }]}>
                    {lines.map((x) => (
                      <tr key={x.l.id} className={x.exceeds ? 'bg-rose-50' : x.over ? 'bg-amber-50' : undefined}>
                        <Td>{x.l.product_code}{x.l.variation && <span className="text-ink-500"> · {x.l.variation}</span>}</Td>
                        <Td right>{fmtNum(x.l.qty_ordered)}</Td><Td right>{fmtNum(x.l.qty_received)}</Td><Td right>{fmtNum(x.l.qty_remaining)}</Td>
                        <Td right><input inputMode="numeric" className="num !w-24 text-right" value={x.st.qty} onChange={(e) => patch(x.l.id, { qty: e.target.value })} aria-label={`Nhận lần này ${x.l.product_code}`} /></Td>
                        <Td right><input inputMode="numeric" className="num !w-20 text-right" value={x.st.rej} onChange={(e) => patch(x.l.id, { rej: e.target.value })} aria-label={`Số lỗi ${x.l.product_code}`} /></Td>
                        <Td><input value={x.st.note} onChange={(e) => patch(x.l.id, { note: e.target.value })} aria-label={`Ghi chú ${x.l.product_code}`} placeholder={x.over ? 'Bắt buộc: lý do nhận vượt' : ''} />
                          {x.exceeds && <div className="text-xs text-rose-700">Vượt đặt + dung sai {tol}% (tối đa {x.limit})</div>}
                          {x.over && <div className="text-xs text-amber-700">Vượt số lượng đặt (trong dung sai {tol}%): cần ghi chú</div>}</Td>
                      </tr>
                    ))}
                  </Table>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <Field label="Ngày nhận"><input type="date" value={receivedOn} max={today()} onChange={(e) => setReceivedOn(e.target.value)} /></Field>
                    <Field label="Ghi chú phiếu" className="sm:col-span-2"><input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <p className="text-xs text-ink-500">Đơn giá nhập lấy theo đơn giá thỏa thuận của lệnh. Hàng lỗi chỉ được ghi nhận, không vào tồn kho.</p>
                    <Button type="submit" loading={post_.isPending} disabled={filled.length === 0}><PackageCheck className="h-4 w-4" />Ghi nhận phiếu nhập ({filled.length} dòng)</Button>
                  </div>
                  {recent.length > 0 && <div><div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Vừa ghi nhận</div><ul className="space-y-1 text-sm">{recent.map((r) => <li key={r} className="rounded bg-emerald-50 px-2 py-1 text-emerald-800">{r}</li>)}</ul></div>}
                </form>
              )}
            </div>
          </Card>
        )}

        <Card title="Lịch sử phiếu nhập" padded={false}>
          {receipts.isLoading && <Spinner />}
          <ErrorBox error={receipts.error} />
          {receipts.data && (list.length === 0 ? <div className="p-4"><Empty>Chưa có phiếu nhập nào.</Empty></div> : (
            <Table head={[{ label: 'Phiếu' }, { label: 'Lệnh' }, { label: 'Ngày nhận' }, { label: 'Kho' }, { label: 'Nhận / Lỗi', right: true }, { label: 'Giá trị', right: true }, { label: 'Trạng thái' }, { label: '', right: true }]}>
              {list.map((r) => (
                <tr key={r.id} className={r.status === 'void' ? 'text-ink-300' : undefined}>
                  <Td><b>{r.number}</b><div className="text-xs text-ink-500">{r.lines.map((l) => `${l.product_code} ×${l.qty_received}`).join(', ')}</div></Td>
                  <Td>{r.order_number ?? <span className="text-ink-300">Không theo lệnh</span>}</Td>
                  <Td>{fmtDateTime(r.received_at)}<div className="text-xs text-ink-500">{r.received_by}</div></Td>
                  <Td>{r.warehouse_name ?? '—'}</Td>
                  <Td right>{fmtNum(r.qty_received)} / {fmtNum(r.qty_rejected)}</Td>
                  <Td right>{fmtVnd(r.value)}</Td>
                  <Td>{r.status === 'void' ? <><Badge tone="red">Đã hủy</Badge><div className="text-xs">{r.void_reason}</div></> : <Badge tone="green">Đã ghi nhận</Badge>} {r.has_over_receipt && <Badge tone="amber">Vượt SL đặt</Badge>}</Td>
                  <Td right>{canWrite && r.status === 'posted' && <Button size="sm" variant="ghost" onClick={() => { voidMut.reset(); setVoiding(r) }}><Ban className="h-4 w-4 text-rose-600" />Hủy phiếu</Button>}</Td>
                </tr>
              ))}
            </Table>
          ))}
        </Card>

        <Card title="Cập nhật giá vốn: gợi ý từ giá nhập" padded={false}>
          <div className="space-y-3 p-4">
            <Notice tone="info">{costs.data?.note ?? 'Giá nhập bình quân gia quyền từ các phiếu nhập, đặt cạnh giá vốn hiện tại của Tài chính.'}{' '}
              {costs.data?.finance_visible ? <Link to="/finance/costs" className="font-medium underline">Mở Tài chính &gt; Giá vốn</Link> : <span>Bạn không có quyền xem giá vốn Tài chính; nhờ Owner/Admin đối chiếu tại Tài chính &gt; Giá vốn.</span>}</Notice>
            {costs.isLoading && <Spinner />}
            {costs.data && costs.data.items.length === 0 && <Empty>Chưa có phiếu nhập nào có đơn giá.</Empty>}
            {costs.data && costs.data.items.length > 0 && (
              <Table head={[{ label: 'Sản phẩm' }, { label: 'SL nhập', right: true }, { label: 'Giá nhập bình quân', right: true }, { label: 'Giá nhập gần nhất', right: true }, { label: 'Giá vốn Tài chính', right: true }, { label: 'Chênh lệch', right: true }]}>
                {costs.data.items.map((c) => (
                  <tr key={c.product_code}><Td>{c.product_code}<div className="text-xs text-ink-500">{c.name}</div></Td><Td right>{fmtNum(c.received_qty)}</Td>
                    <Td right>{fmtVnd(c.avg_received_cost)}</Td><Td right>{fmtVnd(c.last_received_cost)}</Td>
                    <Td right>{c.finance_cost != null ? fmtVnd(c.finance_cost) : c.finance_kind === 'structure' ? <span className="text-xs text-ink-500">Theo cấu trúc biến thể ({c.finance_variants.map((v) => `${v.name}${v.amount ? ` ${fmtNum(v.amount)}` : ''}`).join(', ')})</span> : <span className="text-ink-300">{costs.data.finance_visible ? 'Chưa có' : 'Ẩn theo quyền'}</span>}</Td>
                    <Td right className={c.diff == null ? '' : c.diff > 0 ? 'text-rose-600' : 'text-emerald-600'}>{c.diff == null ? '—' : `${c.diff > 0 ? '+' : ''}${fmtNum(c.diff)} (${fmtPct(c.diff_pct)})`}</Td></tr>
                ))}
              </Table>
            )}
          </div>
        </Card>
      </div>

      <Modal open={!!voiding} title={`Hủy phiếu nhập ${voiding?.number ?? ''}`} onClose={() => setVoiding(null)}
        footer={<><Button variant="secondary" onClick={() => setVoiding(null)}>Không hủy</Button><Button variant="danger" loading={voidMut.isPending} disabled={voidReason.trim().length < 3} onClick={() => voiding && voidMut.mutate(voiding)}>Hủy phiếu</Button></>}>
        <div className="space-y-3 text-sm">
          <p>Phiếu được đánh dấu Đã hủy và hệ thống ghi <b>bút toán đảo</b> trừ lại tồn kho; số liệu gốc của phiếu và dòng sổ kho ban đầu vẫn được giữ để tra cứu. Số lượng đã nhận của lệnh được giảm tương ứng.</p>
          <label className="field block"><span>Lý do hủy (bắt buộc)</span><input value={voidReason} onChange={(e) => setVoidReason(e.target.value)} /></label>
          <ErrorBox error={voidMut.error} />
        </div>
      </Modal>
    </>
  )
}
