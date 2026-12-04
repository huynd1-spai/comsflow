import { FlowHeader } from '../../components/returns-flow'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw, ScanLine, Undo2, Volume2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Spinner, Stat } from '../../components/ui'
import { CaseTable, ReadOnlyNotice, useReturnCarriers, useReturnWarehouses, useReturnsAccess } from '../../components/returns-parts'
import { SessionPanel } from '../../components/returns-session'
import {
  CameraScanner, CameraToggle, MethodSwitch, isRetryable, newRequestId, playSound, prepareSound, useBarcodeInput, vibrate, type ScanMethod, type Sound,
} from '../../components/wms-scanner'
import { channelLabel, errText, fmtDateTime, type CaseBrief } from '../../components/returns-model'
import { get, post } from '../../lib/api'
import { fmtNum } from '../../lib/format'
import { useNavigate } from 'react-router-dom'

type Outcome = 'received' | 'duplicate' | 'needs_confirmation'
interface Candidate { parcel_id: string | null; case_id: string; number: string; external_id: string; order_number: string; order_channel: string; shop: string; pending_parcel_ids?: string[] }
interface ScanResponse {
  outcome: Outcome; message: string; code: string; case_id: string | null; case_number: string | null; match_state: string; at: string; employee: string
  carrier_name: string; candidates: Candidate[]; items: { product_code: string; variation: string; qty: number }[]; event_id: number; replayed: boolean
}
interface Payload {
  code: string; warehouse_id?: number; request_id: string; method: ScanMethod; carrier_id: string | null; session_id: string | null; note: string; confirm_case_ids?: string[]
}
interface Pending { total: number; items: CaseBrief[]; ageing: { bucket: string; count: number }[] }
interface Recent { id: number; at: string; result: string; code: string; message: string; case_id: string | null; number: string; by: string }

const OUTCOME: Record<Outcome, { box: string; title: string; sound: Sound }> = {
  received: { box: 'bg-emerald-600 text-white', title: 'ĐÃ NHẬN KIỆN · CHỜ KIỂM', sound: 'success' },
  duplicate: { box: 'bg-amber-400 text-ink-900', title: 'ĐÃ NHẬN TRƯỚC ĐÓ', sound: 'duplicate' },
  needs_confirmation: { box: 'bg-orange-500 text-white', title: 'MÃ KHỚP NHIỀU HỒ SƠ · XÁC NHẬN TRƯỚC KHI NHẬN', sound: 'duplicate' },
}
const RECENT_NAME: Record<string, string> = { received: 'Đã nhận', duplicate: 'Trùng', unknown: 'Chờ nguồn (cũ)', ambiguous: 'Cần xác minh', needs_confirmation: 'Cần xác nhận', undo_receive: 'Hoàn tác' }

const stored = (key: string) => { try { return localStorage.getItem(key) ?? '' } catch { return '' } }
const store = (key: string, value: string) => { try { localStorage.setItem(key, value) } catch { /* private mode */ } }

export default function ReturnsReceiving() {
  const { canWrite } = useReturnsAccess()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const warehouses = useReturnWarehouses()
  const carriers = useReturnCarriers()
  const [warehouse, setWarehouse] = useState(() => stored('returns.warehouse'))
  const [carrier, setCarrier] = useState('')
  const [sessionId, setSessionId] = useState('')
  const [method, setMethod] = useState<'manual' | 'hid'>(() => (stored('returns.method') === 'manual' ? 'manual' : 'hid'))
  const [sound, setSound] = useState(() => stored('returns.sound') !== '0')
  const [camera, setCamera] = useState(false)
  const [code, setCode] = useState('')
  const [last, setLast] = useState<{ response: ScanResponse; payload: Payload } | null>(null)
  const [fail, setFail] = useState<{ code: string; message: string } | null>(null)
  const [unconfirmed, setUnconfirmed] = useState<Payload[]>([])
  const [waiting, setWaiting] = useState(0)
  const [undoing, setUndoing] = useState<{ event_id: number; code: string } | null>(null)
  const [undoReason, setUndoReason] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const chain = useRef<Promise<void>>(Promise.resolve())

  const pending = useQuery({ queryKey: ['returns', 'pending'], queryFn: () => get<Pending>('/returns/receiving/pending') })
  const recent = useQuery({ queryKey: ['returns', 'recent'], queryFn: () => get<Recent[]>('/returns/receiving/recent', { limit: 15 }) })

  const focus = () => { window.setTimeout(() => input.current?.focus(), 0) }
  useEffect(() => { if (canWrite) focus() }, [canWrite, method])

  const feedback = (kind: Sound) => { if (sound) playSound(kind); vibrate(kind === 'success') }
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['returns'] }) }

  async function send(payload: Payload) {
    try {
      const response = await post<ScanResponse>('/returns/receiving/scan', payload)
      setLast({ response, payload }); setFail(null)
      setUnconfirmed((list) => list.filter((p) => p.request_id !== payload.request_id))
      feedback(OUTCOME[response.outcome].sound)
      refresh()
    } catch (e) {
      const unknown = isRetryable(e)
      setLast(null)
      setFail({ code: payload.code, message: unknown ? 'Chưa rõ máy chủ đã nhận hay chưa. Bấm “Gửi lại an toàn”: không bị ghi nhận hai lần.' : errText(e) })
      setUnconfirmed((list) => {
        const rest = list.filter((p) => p.request_id !== payload.request_id)
        return unknown ? [...rest, payload] : rest
      })
      feedback('error')
    }
  }
  function enqueue(payload: Payload) {
    setWaiting((n) => n + 1)
    chain.current = chain.current.then(() => send(payload)).finally(() => setWaiting((n) => n - 1))
  }
  function accept(value: string, how: ScanMethod) {
    prepareSound()
    setCode(''); setLast(null); setFail(null)
    enqueue({ code: value, ...(warehouse ? { warehouse_id: Number(warehouse) } : {}), request_id: newRequestId(), method: how, carrier_id: carrier || null, session_id: sessionId || null, note: '' })
    focus()
  }
  const barcode = useBarcodeInput({ value: code, setValue: setCode, method, onSubmit: accept, onReject: (message) => { setLast(null); setFail({ code: '', message }); feedback('error') } })

  const undo = useMutation({ meta: { success: 'Đã hoàn tác lượt nhận.' },
    mutationFn: () => post('/returns/receiving/undo', { event_id: undoing!.event_id, reason: undoReason }),
    onSuccess: () => { setUndoing(null); setUndoReason(''); setLast(null); refresh() },
  })

  const result = last?.response
  const ui = result ? OUTCOME[result.outcome] : null

  return (
    <>
      <FlowHeader title="Quét nhận kiện. Sẵn sàng kiểm hàng." subtitle="Quét mã vận đơn, mã đơn hoặc mã yêu cầu hoàn. Một lần quét nhận mọi kiện còn chờ của hồ sơ. Mã không có trong hệ thống sẽ báo lỗi và không ghi gì; nhận kiện chưa phải là đã kiểm hàng." step="receive" />
      {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {canWrite && (
            <Card title="Tít nhận kiện · Chưa bóc, chưa kiểm" description="Quét xong tự ghi nhận nếu khớp rõ ràng. Chỉ báo thành công khi máy chủ đã lưu.">
              <div className="space-y-3">
                <MethodSwitch value={method} onChange={(v) => { setMethod(v); store('returns.method', v); barcode.reset(); setCode(''); focus() }} />
                <form onSubmit={(e) => { e.preventDefault(); barcode.submit() }} className="flex flex-col gap-2 sm:flex-row">
                  <input {...barcode.inputProps} key={method} ref={input} value={code} aria-label="Mã vận đơn, mã đơn hoặc mã yêu cầu hoàn" autoFocus
                    className="!py-3 !font-mono !text-xl" placeholder={method === 'hid' ? 'Đưa súng quét vào ô này…' : 'Nhập hoặc dán mã rồi Enter…'} />
                  <Button type="submit" disabled={!code.trim()}><ScanLine className="h-4 w-4" />Nhận kiện</Button>
                </form>
                <div className="flex flex-wrap items-center gap-4">
                  <CameraToggle open={camera} disabled={false} onToggle={() => { prepareSound(); setCamera(!camera) }} />
                  <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={sound} onChange={(e) => { setSound(e.target.checked); store('returns.sound', e.target.checked ? '1' : '0') }} /><Volume2 className="h-4 w-4" />Âm thanh (3 kiểu: nhận được, cần chú ý, lỗi)</label>
                  {waiting > 0 && <span className="text-sm text-ink-500" aria-live="polite">Đang xác minh {waiting} mã…</span>}
                </div>
                {camera && <CameraScanner onCode={(v) => accept(v, 'camera')} />}
              </div>

              <div className="mt-4" role="status" aria-live="assertive">
                {fail && <div className="rounded-2xl bg-rose-600 p-5 text-center text-white"><div className="text-2xl font-black">LỖI · CHƯA GHI NHẬN</div>{fail.code && <div className="mt-1 break-all font-mono text-xl">{fail.code}</div>}<div className="mt-1">{fail.message}</div></div>}
                {result && ui && (
                  <div className={`rounded-2xl p-5 text-center ${ui.box}`}>
                    <div className="text-3xl font-black tracking-wide">{ui.title}</div>
                    <div className="mt-2 break-all font-mono text-2xl font-bold">{result.code}</div>
                    <div className="mt-1">{result.message}</div>
                    <div className="mt-1 text-sm opacity-90">{[result.carrier_name, result.employee, fmtDateTime(result.at)].filter(Boolean).join(' · ')}</div>
                    {result.items.length > 0 && <div className="mx-auto mt-2 max-w-xl rounded-lg bg-white/90 p-2 text-sm text-ink-900">Cần nhận: {result.items.map((i) => `${i.product_code}${i.variation ? ` (${i.variation})` : ''} × ${i.qty}`).join(', ')}</div>}
                    <div className="mt-3 flex flex-wrap justify-center gap-2">
                      {result.case_id && result.outcome !== 'needs_confirmation' && <Button variant="secondary" onClick={() => navigate(`/returns/inspection?case=${result.case_id}`)}>Kiểm hàng {result.case_number ?? ''} →</Button>}
                      {result.outcome === 'received' && <Button variant="secondary" onClick={() => setUndoing({ event_id: result.event_id, code: result.code })}><Undo2 className="h-4 w-4" />Hoàn tác lượt này</Button>}
                                          </div>
                    {result.outcome === 'needs_confirmation' && (
                      <div className="mt-3 rounded-lg bg-white p-3 text-left text-sm text-ink-900">
                        <p className="mb-2">Mã này khớp <b>{result.candidates.length}</b> hồ sơ. Kiểm đúng danh sách rồi xác nhận để nhận hết kiện còn chờ của các hồ sơ này.</p>
                        <ul className="divide-y divide-ink-100">
                          {result.candidates.map((c) => <li key={c.case_id} className="py-1.5"><b>{c.number}</b> · {channelLabel(c.order_channel)} {c.shop} · đơn {c.order_number} · yêu cầu {c.external_id}</li>)}
                        </ul>
                        <div className="mt-3"><Button size="sm" disabled={waiting > 0} onClick={() => enqueue({ ...last!.payload, confirm_case_ids: result.candidates.map((c) => c.case_id), request_id: newRequestId() })}>Xác nhận nhận cả {result.candidates.length} hồ sơ</Button></div>
                      </div>
                    )}
                  </div>
                )}
              </div>
              {unconfirmed.length > 0 && (
                <div className="mt-3">
                  <Notice tone="warning">
                    <b>{unconfirmed.length} lượt chưa rõ kết quả.</b>
                    <div className="mt-2 flex flex-wrap gap-2">{unconfirmed.map((p) => <Button key={p.request_id} size="sm" variant="secondary" disabled={waiting > 0} onClick={() => enqueue(p)}><RotateCcw className="h-4 w-4" />Gửi lại an toàn {p.code}</Button>)}</div>
                  </Notice>
                </div>
              )}
              <details className="mt-4 rounded-lg border border-ink-100 p-3">
                <summary className="cursor-pointer text-sm font-medium text-ink-700">Tùy chọn kho, hãng và phiên bàn giao</summary>
                <div className="mt-3 space-y-4">
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Kho nhận (tùy chọn)">
                  <select value={warehouse} onChange={(e) => { setWarehouse(e.target.value); store('returns.warehouse', e.target.value); setSessionId(''); focus() }}>
                    <option value="">— Không chọn —</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                  </select>
                </Field>
                <Field label="Hãng đang giao (tùy chọn)">
                  <select value={carrier} onChange={(e) => { setCarrier(e.target.value); focus() }}>
                    <option value="">— Tự nhận diện —</option>{(carriers.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                  </select>
                </Field>
              </div>
                  <SessionPanel warehouse={warehouse} selected={sessionId} onSelect={setSessionId} canScan />
                </div>
              </details>
            </Card>
          )}


          <Card title={`Đã nhận, chưa kiểm xong (${fmtNum(pending.data?.total ?? 0)})`} padded={false}>
            {pending.isLoading ? <Spinner /> : pending.error ? <div className="p-4"><ErrorBox error={pending.error} /></div>
              : <CaseTable rows={pending.data?.items ?? []} onOpen={(id) => navigate(`/returns/inspection?case=${id}`)} empty="Không còn kiện nào chờ kiểm." />}
          </Card>
        </div>

        <div className="space-y-6">
          <Stat label="Hồ sơ chờ kiểm" value={fmtNum(pending.data?.total ?? 0)} />
          <Card title="Tuổi kiện chưa kiểm">
            <ul className="space-y-1 text-sm">{pending.data?.ageing.map((b) => <li key={b.bucket} className="flex justify-between"><span>{b.bucket} ngày</span><span className="num font-medium">{b.count}</span></li>)}</ul>
          </Card>
          <Card title="Vừa quét gần đây">
            {recent.isLoading ? <Spinner /> : !recent.data?.length ? <Empty>Chưa có lượt quét nào.</Empty> : (
              <ul className="space-y-2 text-sm">
                {recent.data.map((r) => (
                  <li key={r.id} className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-mono">{r.code}</div>
                      <div className="text-xs text-ink-500">{fmtDateTime(r.at)}{r.by ? ` · ${r.by}` : ''}{r.case_id && <> · <Link className="text-brand-700 underline" to={`/returns/inspection?case=${r.case_id}`}>{r.number}</Link></>}</div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <Badge tone={r.result === 'received' ? 'green' : r.result === 'unknown' ? 'blue' : r.result === 'undo_receive' ? 'gray' : 'amber'}>{RECENT_NAME[r.result] ?? r.result}</Badge>
                      {r.result === 'received' && canWrite && <button type="button" className="rounded p-1 text-ink-500 hover:bg-ink-100" aria-label={`Hoàn tác ${r.code}`} onClick={() => { undo.reset(); setUndoing({ event_id: r.id, code: r.code }) }}><Undo2 className="h-4 w-4" /></button>}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>

      <Modal open={!!undoing} title={`Hoàn tác lượt nhận ${undoing?.code ?? ''}`} onClose={() => setUndoing(null)}
        footer={<><Button variant="secondary" onClick={() => setUndoing(null)}>Quay lại</Button><Button variant="danger" loading={undo.isPending} disabled={undoReason.trim().length < 8} onClick={() => undo.mutate()}>Hoàn tác</Button></>}>
        <div className="space-y-3 text-sm">
          <p>Chỉ hoàn tác được khi chưa có kiểm hàng hay cập nhật sau lượt nhận và không có bằng chứng nhận khác. Nhân viên kho chỉ hoàn tác lượt của mình trong 10 phút. Lịch sử vẫn được giữ.</p>
          <Field label="Lý do (ít nhất 8 ký tự) *"><input value={undoReason} onChange={(e) => setUndoReason(e.target.value)} /></Field>
          <ErrorBox error={undo.error} />
        </div>
      </Modal>
    </>
  )
}
