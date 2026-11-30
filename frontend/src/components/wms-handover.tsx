import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Printer, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, del, get, post } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Button, Card, Empty, ErrorBox, Field, Modal, Notice, Spinner, Table, Td, Copyable, useConfirm } from './ui'
import { HandoverStatusBadge, MutationError, OrderCell, ReadOnlyNotice, useWmsAccess } from './wms-ui'
import { fmtDateTime, lsGet, type Handover, type HandoverScanResponse } from './wms-model'
import { playSound } from './wms-scanner'

const SCAN_TONE = {
  ok: 'bg-emerald-600 text-white', duplicate: 'bg-amber-400 text-ink-900', rejected: 'bg-rose-600 text-white', not_found: 'bg-rose-600 text-white',
} as const
const SCAN_TITLE = { ok: 'ĐÃ THÊM VÀO PHIẾU', duplicate: 'ĐÃ CÓ TRONG PHIẾU', rejected: 'KHÔNG THÊM ĐƯỢC', not_found: 'KHÔNG TÌM THẤY' } as const

export function HandoverWorkspace({ id, onBack }: { id: string; onBack: () => void }) {
  const [ask, askDialog] = useConfirm()
  const qc = useQueryClient()
  const { canManage: canWrite } = useWmsAccess()
  const detail = useQuery({ queryKey: ['wms', 'handover', id], queryFn: () => get<Handover>(`/wms/handovers/${id}`) })
  const h = detail.data
  const [code, setCode] = useState('')
  const [result, setResult] = useState<HandoverScanResponse | { result: 'error'; message: string; code: string } | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [reason, setReason] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const busy = useRef(false)
  const queue = useRef<string[]>([])
  const sound = lsGet('wms.scan.sound') !== '0'

  const open = h?.status === 'open'
  useEffect(() => { if (open && canWrite) inputRef.current?.focus() }, [open, canWrite])

  async function pump() {
    if (busy.current) return
    busy.current = true
    try {
      while (queue.current.length) {
        const c = queue.current.shift()!
        try {
          const r = await post<HandoverScanResponse>(`/wms/handovers/${id}/scan`, { code: c })
          setResult(r)
          if (sound) playSound(r.result === 'ok' ? 'success' : r.result === 'duplicate' ? 'duplicate' : 'error')
          await qc.invalidateQueries({ queryKey: ['wms', 'handover', id] })
        } catch (e) {
          setResult({ result: 'error', code: c, message: e instanceof ApiError ? e.message : 'Không kết nối được máy chủ.' })
          if (sound) playSound('error')
          if (e instanceof ApiError && e.status === 409) void qc.invalidateQueries({ queryKey: ['wms', 'handover', id] })
        }
      }
    } finally { busy.current = false }
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    const c = code.trim()
    if (!c) return
    queue.current.push(c)
    setCode('')
    inputRef.current?.focus()
    void pump()
  }

  const refresh = () => { void qc.invalidateQueries({ queryKey: ['wms'] }) }
  const remove = useMutation({ meta: { success: 'Đã gỡ kiện khỏi phiếu bàn giao.' },
    mutationFn: (sid: string) => del(`/wms/handovers/${id}/shipments/${sid}`),
    onSuccess: refresh,
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })
  const cancel = useMutation({ meta: { success: 'Đã hủy phiếu bàn giao.' },
    mutationFn: () => post(`/wms/handovers/${id}/cancel`, { version: h!.version, reason }),
    onSuccess: () => { setCancelling(false); setReason(''); refresh() },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })

  const ships = h?.shipments ?? []
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <Button variant="ghost" onClick={onBack}><ArrowLeft className="h-4 w-4" />Danh sách phiếu</Button>
        {h && <Button variant="secondary" onClick={() => window.print()}><Printer className="h-4 w-4" />In phiếu</Button>}
      </div>
      {detail.isLoading && <Spinner />}
      <ErrorBox error={detail.error} onRetry={() => detail.refetch()} />
      {h && (
        <>
          <div className="space-y-4 print:hidden">
            <Card>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-bold">{h.number} <HandoverStatusBadge status={h.status} /></h2>
                  <p className="text-sm text-ink-500">ĐVVC: <b className="text-ink-800">{h.carrier_name}</b> · Kho: {h.warehouse_name ?? '—'} · Tạo bởi {h.created_by_name || '—'} lúc {fmtDateTime(h.created_at)}</p>
                  {h.note && <p className="mt-1 whitespace-pre-line text-sm">Ghi chú: {h.note}</p>}
                </div>
                <div className="text-right">
                  <div className="text-xs uppercase tracking-wide text-ink-500">Số kiện đã quét trong phiếu</div>
                  <div className="num text-3xl font-bold">{fmtNum(h.status === 'confirmed' ? h.expected_count : ships.length)}</div>
                </div>
              </div>
              {h.status === 'confirmed' && (
                <div className="mt-3 grid gap-2 rounded-lg bg-ink-50 p-3 text-sm sm:grid-cols-4">
                  <div>Đã quét<div className="num text-lg font-bold">{fmtNum(h.expected_count)}</div></div>
                  <div>Vận chuyển thực nhận<div className="num text-lg font-bold">{h.carrier_count == null ? 'Không đếm' : fmtNum(h.carrier_count)}</div></div>
                  <div>Chênh lệch<div className={`num text-lg font-bold ${h.discrepancy ? 'text-rose-600' : h.discrepancy === 0 ? 'text-emerald-600' : ''}`}>{h.discrepancy == null ? '—' : `${h.discrepancy > 0 ? '+' : ''}${fmtNum(h.discrepancy)}`}</div></div>
                  <div>Xác nhận<div className="font-medium">{h.confirmed_by_name || '—'} · {fmtDateTime(h.confirmed_at)}</div></div>
                  {h.confirm_note && <div className="sm:col-span-4">Ghi chú xác nhận: <span className="whitespace-pre-line">{h.confirm_note}</span></div>}
                </div>
              )}
            </Card>

            {h.status === 'cancelled' && h.cancel_reason && <Notice tone="info">Lý do hủy: {h.cancel_reason}</Notice>}
            {h.status !== 'open' && <Notice tone={h.status === 'confirmed' ? 'success' : 'warning'}>{h.status === 'confirmed' ? 'Phiếu đã xác nhận và không thể chỉnh sửa. Lịch sử được giữ nguyên.' : 'Phiếu đã hủy; các vận đơn đã được trả về trạng thái "Đã quét xuất kho".'}</Notice>}
            {open && !canWrite && <ReadOnlyNotice />}

            {open && canWrite && (
              <Card title="Quét vận đơn vào phiếu">
                <form onSubmit={submit} className="space-y-3">
                  <label className="field block">
                    <span>Quét mã vận đơn (Enter để thêm). Vận đơn phải đã quét xuất kho và cùng ĐVVC.</span>
                    <input ref={inputRef} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" spellCheck={false} className="!py-3 !font-mono !text-xl" placeholder="Mã vận đơn…" />
                  </label>
                  <div role="status" aria-live="polite" className={`rounded-xl p-4 text-center ${result ? (result.result === 'error' ? SCAN_TONE.rejected : SCAN_TONE[result.result]) : 'border border-dashed border-ink-300 text-ink-500'}`}>
                    {!result && 'Sẵn sàng quét'}
                    {result && (
                      <>
                        <div className="text-2xl font-black tracking-wide">{result.result === 'error' ? 'LỖI' : SCAN_TITLE[result.result]}</div>
                        <div className="mt-1 break-all font-mono text-xl font-bold">{result.code}</div>
                        <div className="mt-1">{result.message}</div>
                      </>
                    )}
                  </div>
                </form>
              </Card>
            )}

            <Card title={`Danh sách kiện (${fmtNum(ships.length)})`} padded={false}
              actions={open && canWrite ? (
                <>
                  <Button size="sm" variant="secondary" onClick={() => setCancelling(true)}>Hủy phiếu</Button>
                  <Button size="sm" disabled={ships.length === 0} onClick={() => setConfirming(true)}>Xác nhận bàn giao</Button>
                </>
              ) : undefined}>
              <div className="p-4">
                {ships.length === 0 ? <Empty>Phiếu chưa có kiện nào. Quét mã vận đơn ở trên để thêm.</Empty> : (
                  <Table head={[{ label: '#', right: true }, { label: 'Mã vận đơn' }, { label: 'Đơn hàng' }, { label: 'ĐVVC' }, { label: 'Quét lúc' }, { label: 'Người quét' }, { label: '' }]}>
                    {ships.map((s, i) => (
                      <tr key={s.id}>
                        <Td right>{i + 1}</Td>
                        <Td className="font-mono"><Copyable value={s.tracking_code} label="mã vận đơn"><Link className="text-brand-700 hover:underline" to={`/wms/shipments?q=${encodeURIComponent(s.tracking_code)}`}>{s.tracking_code}</Link></Copyable></Td>
                        <Td><OrderCell s={s} /></Td>
                        <Td>{s.carrier_name || '—'}</Td>
                        <Td className="num whitespace-nowrap">{fmtDateTime(s.scanned_at)}</Td>
                        <Td>{s.scanned_by_name || '—'}</Td>
                        <Td>{open && canWrite && <button className="rounded p-1 text-rose-600 hover:bg-rose-50" aria-label={`Gỡ ${s.tracking_code} khỏi phiếu`} onClick={() => ask({ title: 'Gỡ kiện khỏi phiếu?', confirmLabel: 'Gỡ kiện', variant: 'danger', body: <>Vận đơn <b>{s.tracking_code}</b> sẽ ra khỏi phiếu bàn giao này. Lượt quét vẫn được giữ.</>, onConfirm: () => remove.mutate(s.id) })}><Trash2 className="h-4 w-4" /></button>}</Td>
                      </tr>
                    ))}
                  </Table>
                )}
                <div className="mt-3"><MutationError error={remove.error} /></div>
                {open && <p className="mt-2 text-xs text-ink-500">Gỡ một kiện chỉ trả nó về "Đã quét xuất kho", không hủy vận đơn.</p>}
              </div>
            </Card>
          </div>

          <HandoverPrint h={h} />

          {confirming && <ConfirmDialog h={h} count={ships.length} onClose={() => setConfirming(false)} onDone={() => { setConfirming(false); refresh() }} />}
          <Modal open={cancelling} title="Hủy phiếu bàn giao" onClose={() => setCancelling(false)}
            footer={<><Button variant="secondary" onClick={() => setCancelling(false)}>Không hủy</Button><Button variant="danger" loading={cancel.isPending} disabled={reason.trim().length < 8} onClick={() => cancel.mutate()}>Xác nhận hủy phiếu</Button></>}>
            <div className="space-y-3 text-sm">
              <p>Phiếu <b>{h.number}</b> chuyển sang <b>Đã hủy</b>. <b>{fmtNum(ships.length)}</b> kiện trong phiếu được giải phóng và quay về "Đã tít đơn" (không bị hủy); phiếu đã hủy không mở lại được.</p>
              <Field label="Lý do (ít nhất 8 ký tự) *"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
              <MutationError error={cancel.error} />
            </div>
          </Modal>
        </>
      )}
      {askDialog}
    </div>
  )
}

function ConfirmDialog({ h, count, onClose, onDone }: { h: Handover; count: number; onClose: () => void; onDone: () => void }) {
  const [carrierCount, setCarrierCount] = useState('')
  const [note, setNote] = useState('')
  const given = carrierCount.trim() !== ''
  const n = Number(carrierCount)
  const valid = !given || (Number.isInteger(n) && n >= 0)
  const diff = given && valid ? n - count : 0
  const save = useMutation({
    mutationFn: () => post(`/wms/handovers/${h.id}/confirm`, { version: h.version, carrier_count: given ? n : null, note }),
    onSuccess: onDone,
    onError: (e) => { if (e instanceof ApiError && e.status === 409) onDone() },
  })
  return (
    <Modal open title={`Xác nhận bàn giao ${h.number}`} onClose={onClose}
      footer={<><Button variant="secondary" onClick={onClose}>Quay lại</Button>
        <Button loading={save.isPending} disabled={!valid || (diff !== 0 && !note.trim())} onClick={() => save.mutate()}>Xác nhận bàn giao</Button></>}>
      <div className="space-y-4 text-sm">
        <Notice tone="warning">Sau khi xác nhận, phiếu <b>không thể sửa</b> và {fmtNum(count)} kiện chuyển sang "Đã bàn giao". Hãy đếm lại cùng nhân viên vận chuyển trước khi xác nhận.</Notice>
        <div className="grid grid-cols-2 gap-3">
          <div className="rounded-lg bg-ink-50 p-3">Đã quét trong phiếu<div className="num text-2xl font-bold">{fmtNum(count)}</div></div>
          <Field label="Số kiện vận chuyển thực nhận (nên đếm)">
            <input type="number" min={0} autoFocus value={carrierCount} onChange={(e) => setCarrierCount(e.target.value)} className="!text-lg" />
          </Field>
        </div>
        <div aria-live="polite" className={`rounded-lg p-3 font-medium ${!given ? 'bg-ink-50 text-ink-700' : valid && diff === 0 ? 'bg-emerald-50 text-emerald-800' : 'bg-rose-50 text-rose-800'}`}>
          {!given ? 'Chưa nhập số đếm của vận chuyển: phiếu được xác nhận theo danh sách kiện.' : valid ? (diff === 0 ? 'Khớp số kiện.' : `Chênh lệch ${diff > 0 ? '+' : ''}${diff} kiện (${diff < 0 ? 'vận chuyển nhận thiếu' : 'vận chuyển nhận dư'}). Bắt buộc ghi chú lý do.`) : 'Nhập số nguyên không âm.'}
        </div>
        <Field label={diff !== 0 ? 'Ghi chú chênh lệch *' : 'Ghi chú (không bắt buộc)'} hint="Hệ thống chỉ ghi nhận số lượng chênh lệch; chưa chỉ rõ kiện nào thiếu/dư.">
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <MutationError error={save.error} />
      </div>
    </Modal>
  )
}

/** Print-only view (window.print). The stylesheet hides the rest of the app while printing. */
function HandoverPrint({ h }: { h: Handover }) {
  const ships = h.shipments ?? []
  return (
    <>
      <style>{`
        #wms-print { display: none; }
        @media print {
          body * { visibility: hidden !important; }
          #wms-print, #wms-print * { visibility: visible !important; }
          #wms-print { display: block !important; position: absolute; left: 0; top: 0; width: 100%; padding: 12mm; color: #000; background: #fff; font-size: 12px; }
          #wms-print table { width: 100%; border-collapse: collapse; margin-top: 8px; }
          #wms-print th, #wms-print td { border: 1px solid #000; padding: 3px 6px; text-align: left; }
          #wms-print .sign { display: flex; justify-content: space-between; margin-top: 40px; text-align: center; }
          #wms-print .sign > div { width: 45%; }
        }
      `}</style>
      <div id="wms-print" aria-hidden>
        <h1 style={{ fontSize: 20, fontWeight: 700, textAlign: 'center' }}>PHIẾU BÀN GIAO VẬN CHUYỂN</h1>
        <p style={{ textAlign: 'center' }}>Số: <b>{h.number}</b>{h.status !== 'confirmed' && <b> — {h.status === 'open' ? 'BẢN NHÁP (CHƯA XÁC NHẬN)' : 'ĐÃ HỦY'}</b>}</p>
        <p>Đơn vị vận chuyển: <b>{h.carrier_name}</b> &nbsp;|&nbsp; Kho: {h.warehouse_name ?? '—'} &nbsp;|&nbsp; Ngày tạo: {fmtDateTime(h.created_at)}</p>
        <p>Số kiện đã quét: <b>{h.status === 'confirmed' ? h.expected_count : ships.length}</b>
          {h.status === 'confirmed' && h.carrier_count != null && <> &nbsp;|&nbsp; Vận chuyển thực nhận: <b>{h.carrier_count}</b> &nbsp;|&nbsp; Chênh lệch: <b>{(h.discrepancy ?? 0) > 0 ? '+' : ''}{h.discrepancy}</b></>}</p>
        {h.note && <p>Ghi chú: {h.note}</p>}
        {h.confirm_note && <p>Ghi chú xác nhận: {h.confirm_note}</p>}
        <table>
          <thead><tr><th>STT</th><th>Mã vận đơn</th><th>Mã đơn hàng</th><th>Quét lúc</th></tr></thead>
          <tbody>{ships.map((s, i) => <tr key={s.id}><td>{i + 1}</td><td>{s.tracking_code}</td><td>{s.order_number || s.order_ref || ''}</td><td>{fmtDateTime(s.scanned_at)}</td></tr>)}</tbody>
        </table>
        <div className="sign">
          <div><b>Người giao (kho)</b><br />{h.confirmed_by_name || h.created_by_name}<br /><br />(Ký, ghi rõ họ tên)</div>
          <div><b>Nhân viên vận chuyển</b><br />{h.carrier_name}<br /><br />(Ký, ghi rõ họ tên)</div>
        </div>
        {h.status === 'confirmed' && <p style={{ marginTop: 16, fontSize: 11 }}>Xác nhận lúc {fmtDateTime(h.confirmed_at)} bởi {h.confirmed_by_name}.</p>}
      </div>
    </>
  )
}
