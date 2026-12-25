import { useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw, ScanLine, Vibrate, Volume2 } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, Card, Empty, ErrorBox, Field, Notice, PageHeader, Spinner, Stat, Table, Td, Copyable } from '../../components/ui'
import { ResultBadge, WarehouseSelect, useCarriers, useWmsAccess } from '../../components/wms-ui'
import {
  CameraScanner, CameraToggle, MethodSwitch, isRetryable, newRequestId, playSound, prepareSound, useBarcodeInput, vibrate, type ScanMethod, type Sound,
} from '../../components/wms-scanner'
import {
  CHANNEL_LABEL, STATE_NAME, fmtDateTime, fmtTime, lsGet, lsSet, orderLabel, type ActiveShift, type ScanContext, type ScanLogEntry, type ScanResponse, type ScanResult,
} from '../../components/wms-model'
import { ApiError, get, post } from '../../lib/api'
import { fmtNum } from '../../lib/format'

interface Payload { code: string; warehouse_id: number; shift_id: string; carrier_id: string | null; method: ScanMethod; request_id: string }
type Banner = { kind: 'result'; resp: ScanResponse } | { kind: 'error'; code: string; message: string; unknown: boolean } | null

const TONE: Partial<Record<ScanResult, { box: string; title: string }>> = {
  ok: { box: 'bg-emerald-600 text-white', title: 'ĐÃ TÍT ĐƠN' },
  duplicate: { box: 'bg-amber-400 text-ink-900', title: 'QUÉT TRÙNG' },
  pending: { box: 'bg-sky-600 text-white', title: 'ĐÃ LƯU · CHỜ ĐỐI SOÁT' },
  cancelled: { box: 'bg-rose-600 text-white', title: 'ĐƠN ĐÃ HỦY' },
  blocked: { box: 'bg-rose-600 text-white', title: 'KHÔNG ĐƯỢC XUẤT' },
  warehouse_mismatch: { box: 'bg-rose-600 text-white', title: 'SAI KHO' },
  carrier_mismatch: { box: 'bg-rose-600 text-white', title: 'SAI HÃNG VẬN CHUYỂN' },
  invalid: { box: 'bg-rose-600 text-white', title: 'MÃ KHÔNG HỢP LỆ' },
}
const SOUND = (r: ScanResult): Sound => (r === 'ok' ? 'success' : r === 'duplicate' || r === 'pending' ? 'duplicate' : 'error')

export default function WmsScan() {
  const qc = useQueryClient()
  const { canScan, isOffice } = useWmsAccess()
  const carriers = useCarriers()
  const [warehouse, setWarehouse] = useState(() => lsGet('wms.scan.warehouse'))
  const [shiftChoice, setShiftChoice] = useState('')
  const [carrier, setCarrier] = useState('')
  const [method, setMethod] = useState<'manual' | 'hid'>(() => (lsGet('wms.scan.method') === 'manual' ? 'manual' : 'hid'))
  const [sound, setSound] = useState(() => lsGet('wms.scan.sound') !== '0')
  const [buzz, setBuzz] = useState(() => lsGet('wms.scan.vibrate') !== '0')
  const [camera, setCamera] = useState(false)
  const [code, setCode] = useState('')
  const [banner, setBanner] = useState<Banner>(null)
  const [waiting, setWaiting] = useState(0)
  const [unconfirmed, setUnconfirmed] = useState<Payload[]>([])
  const [starting, setStarting] = useState<unknown>(null)
  const [clock, setClock] = useState(() => Date.now())
  const input = useRef<HTMLInputElement>(null)
  const chain = useRef<Promise<void>>(Promise.resolve())

  const ctx = useQuery({ queryKey: ['wms', 'scan-context'], queryFn: () => get<ScanContext>('/wms/scan/context'), refetchInterval: 60_000 })
  const recent = useQuery({ queryKey: ['wms', 'scan-recent'], queryFn: () => get<ScanLogEntry[]>('/wms/scan/recent', { limit: 15, mine: true }), refetchInterval: 15_000 })

  useEffect(() => { const t = window.setInterval(() => setClock(Date.now()), 15_000); return () => window.clearInterval(t) }, [])
  const running = (ctx.data?.shifts ?? []).filter((s: ActiveShift) => new Date(s.ends_at).getTime() > clock)
  const here = running.filter((s) => String(s.warehouse_id ?? '') === warehouse)
  const shift = here.find((s) => s.id === shiftChoice) ?? here[0]
  // with no remembered warehouse, follow the running shift
  const first = running[0]?.warehouse_id
  useEffect(() => { if (!warehouse && first) setWarehouse(String(first)) }, [warehouse, first])

  const focus = useCallback(() => { window.setTimeout(() => input.current?.focus(), 0) }, [])
  useEffect(() => { if (canScan) focus() }, [canScan, method, shift?.id, focus])

  const feedback = (kind: Sound) => {
    if (sound) playSound(kind)
    if (buzz) vibrate(kind === 'success')
  }

  async function send(payload: Payload) {
    try {
      const resp = await post<ScanResponse>('/wms/scan', payload)
      setBanner({ kind: 'result', resp })
      setUnconfirmed((list) => list.filter((p) => p.request_id !== payload.request_id))
      feedback(SOUND(resp.result))
      qc.setQueryData<ScanContext>(['wms', 'scan-context'], (old) => (old ? { ...old, ...resp.counters } : old))
      void qc.invalidateQueries({ queryKey: ['wms', 'scan-recent'] })
    } catch (e) {
      const unknown = isRetryable(e)
      const message = unknown
        ? 'Chưa rõ máy chủ đã nhận hay chưa. Bấm “Gửi lại an toàn”: lượt này không bị đếm hai lần.'
        : ((e as ApiError).errors[0] ?? (e as Error).message)
      setBanner({ kind: 'error', code: payload.code, message, unknown })
      setUnconfirmed((list) => {
        const rest = list.filter((p) => p.request_id !== payload.request_id)
        return unknown ? [...rest, payload] : rest
      })
      if (!unknown) void ctx.refetch()
      feedback('error')
    }
  }

  /** Scans are sent one after another in the order they were read. */
  function enqueue(payload: Payload) {
    setWaiting((n) => n + 1)
    chain.current = chain.current.then(() => send(payload)).finally(() => setWaiting((n) => n - 1))
  }

  function accept(value: string, how: ScanMethod) {
    prepareSound()
    if (!shift || !warehouse) {
      setBanner({ kind: 'error', code: value, message: 'Chưa có ca đang chạy tại kho đang chọn. Chọn đúng kho hoặc mở ca trước khi quét.', unknown: false })
      feedback('error')
      return
    }
    setCode('')
    setBanner(null)
    enqueue({ code: value, warehouse_id: Number(warehouse), shift_id: shift.id, carrier_id: carrier || null, method: how, request_id: newRequestId() })
    focus()
  }

  const barcode = useBarcodeInput({
    value: code, setValue: setCode, method, onSubmit: accept,
    onReject: (message) => { setBanner({ kind: 'error', code: '', message, unknown: false }); feedback('error') },
  })

  async function startShift() {
    setStarting(null)
    try {
      const s = await post<ActiveShift>('/wms/shifts/start-self', { warehouse_id: Number(warehouse) })
      await ctx.refetch()
      setShiftChoice(s.id)
      focus()
    } catch (e) { setStarting(e) }
  }

  const c = ctx.data
  const resp = banner?.kind === 'result' ? banner.resp : null
  const tone = resp ? TONE[resp.result] : null
  const sh = resp?.shipment

  return (
    <>
      <PageHeader title="Quét vận đơn" subtitle={c ? `${c.staff ? `Nhân viên: ${c.staff.name}` : `Tài khoản: ${c.user.name}`} · ${shift ? `Ca: ${shift.name} (đến ${fmtTime(shift.ends_at).slice(0, 5)})` : 'Chưa có ca đang chạy tại kho này'}` : undefined} />
      {!canScan && <div className="mb-4"><Notice tone="info">Bạn chỉ có quyền xem. Quét xuất kho dành cho nhân viên kho và quản lý.</Notice></div>}
      <div className="space-y-6">
        {canScan && (
          <Card>
            <div className="grid gap-3 sm:grid-cols-3">
              <WarehouseSelect value={warehouse} onChange={(v) => { setWarehouse(v); lsSet('wms.scan.warehouse', v); setShiftChoice(''); focus() }} label="Kho đang quét *" emptyLabel="— Chọn kho —" />
              <Field label="Ca làm việc">
                <select value={shift?.id ?? ''} onChange={(e) => setShiftChoice(e.target.value)} disabled={!here.length}>
                  {!here.length && <option value="">Không có ca đang chạy</option>}
                  {here.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </Field>
              <Field label="Chỉ nhận hãng (tùy chọn)">
                <select value={carrier} onChange={(e) => { setCarrier(e.target.value); focus() }}>
                  <option value="">Tất cả hãng</option>
                  {(carriers.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </select>
              </Field>
            </div>

            {c && !shift && (
              <div className="mt-3">
                <Notice tone="warning">
                  <p><b>Cần một ca đang chạy tại kho đã chọn</b> để mỗi lượt quét ghi đúng người và thời gian.</p>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    {c.can_start_shift
                      ? <Button size="sm" disabled={!warehouse} onClick={() => void startShift()}>Mở ca cho tôi (đến hết hôm nay)</Button>
                      : <span>Nhờ quản lý phân ca cho tài khoản của bạn tại kho này.</span>}
                    {isOffice && <Link className="text-sm font-medium underline" to="/wms/staff">Nhân viên &amp; ca làm việc</Link>}
                    <Button size="sm" variant="secondary" onClick={() => void ctx.refetch()}>Tải lại phân ca</Button>
                  </div>
                </Notice>
                <div className="mt-2"><ErrorBox error={starting} /></div>
              </div>
            )}

            <div className="mt-4 space-y-3">
              <MethodSwitch value={method} onChange={(v) => { setMethod(v); lsSet('wms.scan.method', v); barcode.reset(); setCode(''); focus() }} />
              <form onSubmit={(e) => { e.preventDefault(); barcode.submit() }} className="flex flex-col gap-2 sm:flex-row">
                <div className="relative flex-1">
                  <ScanLine className="pointer-events-none absolute left-3 top-4 h-5 w-5 text-ink-300" aria-hidden />
                  <input {...barcode.inputProps} key={method} ref={input} value={code} aria-label="Mã vận đơn" autoFocus
                    className="!py-3 !pl-10 !font-mono !text-xl" placeholder={method === 'hid' ? 'Đưa súng quét vào ô này…' : 'Nhập hoặc dán mã rồi Enter…'} />
                </div>
                <Button type="submit" disabled={!shift || !code.trim()}>Xác nhận</Button>
              </form>
              <p className="text-xs text-ink-500">Chế độ súng quét đọc đúng phím gốc nên mã có chữ không bị bộ gõ tiếng Việt làm hỏng. Bấm Esc để xóa ô và quét lại. Quét trước hoặc nhập file trước đều được.</p>
              <div className="flex flex-wrap items-center gap-4">
                <CameraToggle open={camera} disabled={!shift} onToggle={() => { prepareSound(); setCamera(!camera) }} />
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={sound} onChange={(e) => { setSound(e.target.checked); lsSet('wms.scan.sound', e.target.checked ? '1' : '0') }} /><Volume2 className="h-4 w-4" />Âm thanh</label>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={buzz} onChange={(e) => { setBuzz(e.target.checked); lsSet('wms.scan.vibrate', e.target.checked ? '1' : '0') }} /><Vibrate className="h-4 w-4" />Rung</label>
                {waiting > 0 && <span className="text-sm text-ink-500" aria-live="polite">Đang xác minh {waiting} mã…</span>}
              </div>
              {camera && shift && <CameraScanner onCode={(v) => accept(v, 'camera')} />}
            </div>
          </Card>
        )}

        {unconfirmed.length > 0 && (
          <Notice tone="warning">
            <b>{unconfirmed.length} lượt quét chưa rõ kết quả</b> (chưa tính là đã ghi nhận). Giữ trang này và gửi lại.
            <div className="mt-2 flex flex-wrap gap-2">
              {unconfirmed.map((p) => <Button key={p.request_id} size="sm" variant="secondary" disabled={waiting > 0} onClick={() => enqueue(p)}><RotateCcw className="h-4 w-4" />Gửi lại an toàn {p.code}</Button>)}
            </div>
          </Notice>
        )}

        {canScan && (
          <div role="status" aria-live={resp && resp.result !== 'ok' ? 'assertive' : 'polite'} onClick={focus}
            className={`rounded-2xl p-6 text-center shadow-sm transition ${banner?.kind === 'error' ? 'bg-rose-600 text-white' : tone ? tone.box : 'border border-dashed border-ink-300 bg-white text-ink-500'}`}>
            {!banner && <div className="py-6 text-xl font-semibold">{waiting ? 'Đang xác minh…' : shift ? 'Sẵn sàng quét' : 'Chuẩn bị ca trước khi quét'}</div>}
            {banner?.kind === 'error' && (
              <>
                <div className="text-3xl font-black tracking-wide">{banner.unknown ? 'CHƯA RÕ KẾT QUẢ' : 'LỖI · CHƯA GHI NHẬN'}</div>
                {banner.code && <div className="mt-2 break-all font-mono text-2xl">{banner.code}</div>}
                <div className="mt-1 text-lg">{banner.message}</div>
              </>
            )}
            {resp && tone && (
              <>
                <div className="text-4xl font-black tracking-wide sm:text-5xl">{tone.title}</div>
                <div className="mt-3 break-all font-mono text-3xl font-bold sm:text-4xl">{resp.code}</div>
                <div className="mt-2 text-lg">{resp.message}</div>
                {sh && (
                  <div className="mt-2 text-base opacity-90">
                    {[CHANNEL_LABEL[sh.order_channel] ?? sh.order_channel, sh.carrier_name || 'Chưa rõ ĐVVC', sh.shop].filter(Boolean).join(' · ')}
                    {orderLabel(sh) ? ` · Đơn ${orderLabel(sh)}` : ''} · {STATE_NAME[sh.state]}
                  </div>
                )}
                {sh && sh.items.length > 0 && (
                  <ul className="mx-auto mt-2 max-w-2xl space-y-0.5 rounded-lg bg-white/90 p-2 text-left text-sm text-ink-900">
                    {sh.items.map((i) => <li key={`${i.sku}|${i.color}|${i.size}`} className="flex justify-between gap-3"><span><b>{i.sku}</b> {i.name} {[i.color, i.size].filter(Boolean).join(' / ')}</span><b className="num">× {i.quantity}</b></li>)}
                  </ul>
                )}
                {resp.result === 'duplicate' && resp.first_scan && (
                  <div className="mt-1 text-base">Lần đầu: {fmtDateTime(resp.first_scan.scanned_at)}{resp.first_scan.by ? ` · ${resp.first_scan.by}` : ''}{resp.first_scan.shift ? ` · ${resp.first_scan.shift}` : ''}</div>
                )}
                {resp.result === 'pending' && (
                  <div className="mt-2 text-base">Khi nhập file có mã này (đúng kho và hãng đã chọn), hệ thống tự khớp với giờ và người quét này. Chưa tính là đã tít hay đã bàn giao.
                    {resp.hint && <div className="text-sm opacity-90">Gợi ý theo {resp.hint.source === 'format' ? 'mẫu mã' : 'tiền tố'}: {resp.hint.carrier_name} (chưa xác minh).</div>}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        <section aria-label="Bộ đếm hôm nay" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Stat label="Của tôi: đã tít" value={fmtNum(c?.mine.accepted ?? 0)} sub={c && isOffice ? `Cả kho: ${fmtNum(c.today.accepted)}` : 'Hôm nay'} tone="good" />
          <Stat label="Chờ đối soát" value={fmtNum(c?.mine.pending ?? 0)} sub={c && isOffice ? `Cả kho: ${fmtNum(c.today.pending)}` : 'Chưa tính là đã tít'} />
          <Stat label="Quét trùng" value={fmtNum(c?.mine.duplicate ?? 0)} tone={c && c.mine.duplicate > 0 ? 'bad' : 'neutral'} />
          <Stat label="Lỗi / ngoại lệ" value={fmtNum(c?.mine.rejected ?? 0)} tone={c && c.mine.rejected > 0 ? 'bad' : 'neutral'} />
        </section>
        <ErrorBox error={ctx.error} />

        <Card title="15 lượt quét gần nhất của tôi" padded={false}>
          <div className="p-4">
            {recent.isLoading && <Spinner />}
            <ErrorBox error={recent.error} onRetry={() => recent.refetch()} />
            {recent.data && recent.data.length === 0 && <Empty>Chưa có lượt quét nào.</Empty>}
            {recent.data && recent.data.length > 0 && (
              <Table head={[{ label: 'Giờ' }, { label: 'Mã' }, { label: 'Kết quả' }, { label: 'ĐVVC' }, { label: 'Đơn hàng' }]}>
                {recent.data.map((r) => (
                  <tr key={r.id}>
                    <Td className="num whitespace-nowrap">{fmtTime(r.at)}</Td>
                    <Td className="break-all font-mono"><Copyable value={r.code} label="mã">{r.code}</Copyable></Td>
                    <Td><ResultBadge result={r.result} />{r.reconciled && <span className="ml-1 text-xs text-ink-500">khớp sau</span>}</Td>
                    <Td>{r.carrier_name || '—'}</Td>
                    <Td>{r.order_number || '—'}</Td>
                  </tr>
                ))}
              </Table>
            )}
            <p className="mt-3 text-xs text-ink-500">Lượt quét được giữ nguyên để đối soát và không thể hoàn tác. Quét nhầm thì báo quản lý điều chỉnh kiện.</p>
          </div>
        </Card>
      </div>
    </>
  )
}
