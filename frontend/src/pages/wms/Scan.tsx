import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ScanLine, Volume2, VolumeX } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Card, Empty, ErrorBox, PageHeader, Spinner, Stat, Table, Td } from '../../components/ui'
import {
  ResultBadge, WarehouseSelect, useWmsAccess, ReadOnlyNotice,
} from '../../components/wms-ui'
import {
  beep, fmtDateTime, fmtTime, lsGet, lsSet, orderLabel, type Counters, type RecentScan, type ScanContext, type ScanResponse, type ScanResult,
} from '../../components/wms-model'
import { ApiError, get, post } from '../../lib/api'
import { fmtNum } from '../../lib/format'

type Banner = { kind: 'result'; resp: ScanResponse } | { kind: 'error'; code: string; message: string } | null

const TONE: Record<ScanResult, { box: string; title: string }> = {
  ok: { box: 'bg-emerald-600 text-white', title: 'ĐÃ QUÉT XUẤT KHO' },
  ok_new: { box: 'bg-amber-400 text-ink-900', title: 'ĐÃ TẠO MỚI · CHƯA GẮN ĐƠN' },
  duplicate: { box: 'bg-amber-400 text-ink-900', title: 'QUÉT TRÙNG' },
  rejected: { box: 'bg-rose-600 text-white', title: 'BỊ TỪ CHỐI' },
  not_found: { box: 'bg-rose-600 text-white', title: 'KHÔNG TÌM THẤY' },
}
const SOUND: Record<ScanResult, 'ok' | 'warn' | 'error'> = { ok: 'ok', ok_new: 'warn', duplicate: 'warn', rejected: 'error', not_found: 'error' }

export default function WmsScan() {
  const qc = useQueryClient()
  const { canWrite } = useWmsAccess()
  const [warehouse, setWarehouse] = useState(() => lsGet('wms.scan.warehouse'))
  const [orderMode, setOrderMode] = useState(() => lsGet('wms.scan.ordermode') === '1')
  const [createMissing, setCreateMissing] = useState(() => lsGet('wms.scan.create') !== '0')
  const [sound, setSound] = useState(() => lsGet('wms.scan.sound') !== '0')
  const [code, setCode] = useState('')
  const [order, setOrder] = useState('')
  const [banner, setBanner] = useState<Banner>(null)
  const [pending, setPending] = useState(0)
  const codeRef = useRef<HTMLInputElement>(null)
  const orderRef = useRef<HTMLInputElement>(null)
  const queue = useRef<{ code: string; order: string }[]>([])
  const busy = useRef(false)
  const settings = useRef({ warehouse, orderMode, createMissing, sound })
  settings.current = { warehouse, orderMode, createMissing, sound }

  const ctx = useQuery({ queryKey: ['wms', 'scan-context'], queryFn: () => get<ScanContext>('/wms/scan/context'), refetchInterval: 60_000 })
  const recent = useQuery({ queryKey: ['wms', 'scan-recent'], queryFn: () => get<RecentScan[]>('/wms/scan/recent', { limit: 20 }), refetchInterval: 15_000 })

  const focusInput = () => window.setTimeout(() => (settings.current.orderMode ? orderRef.current : codeRef.current)?.focus(), 0)
  useEffect(() => { if (canWrite) focusInput() }, [canWrite, orderMode])

  async function run(item: { code: string; order: string }) {
    const s = settings.current
    try {
      const resp = await post<ScanResponse>('/wms/scan', {
        code: item.code, warehouse_id: s.warehouse ? Number(s.warehouse) : null, order_ref: item.order || null, create_if_missing: s.createMissing,
      })
      setBanner({ kind: 'result', resp })
      if (s.sound) beep(SOUND[resp.result])
      qc.setQueryData<ScanContext>(['wms', 'scan-context'], (old) => (old ? { ...old, ...(resp.counters as Counters) } : old))
      void qc.invalidateQueries({ queryKey: ['wms', 'scan-recent'] })
      void qc.invalidateQueries({ queryKey: ['wms', 'shipments'] })
    } catch (e) {
      const message = e instanceof ApiError ? (e.errors[0] ?? e.message) : 'Không kết nối được máy chủ. Vận đơn CHƯA được ghi nhận, hãy quét lại.'
      setBanner({ kind: 'error', code: item.code, message })
      if (s.sound) beep('error')
    }
  }

  async function pump() {
    if (busy.current) return
    busy.current = true
    try {
      while (queue.current.length) {
        const item = queue.current.shift()!
        setPending(queue.current.length)
        await run(item)
      }
    } finally { busy.current = false; setPending(0) }
  }

  function submit() {
    const c = code.trim()
    if (!c) return
    queue.current.push({ code: c, order: orderMode ? order.trim() : '' })
    setCode('')
    setOrder('')
    focusInput()
    void pump()
  }
  const onCodeKey = (e: KeyboardEvent) => { if (e.key === 'Enter') { e.preventDefault(); submit() } }
  const onOrderKey = (e: KeyboardEvent) => { if (e.key === 'Enter') { e.preventDefault(); codeRef.current?.focus() } }

  const c = ctx.data
  const resp = banner?.kind === 'result' ? banner.resp : null
  const tone = resp ? TONE[resp.result] : null
  const sh = resp?.shipment

  return (
    <>
      <PageHeader
        title="Quét vận đơn"
        subtitle={c ? `${c.staff ? `Nhân viên: ${c.staff.name}` : `Tài khoản: ${c.user.name} (chưa gắn hồ sơ nhân viên)`} · ${c.shift ? `Ca: ${c.shift.name} (${c.shift.start}–${c.shift.end})` : 'Hôm nay chưa được phân ca'}` : undefined}
      />
      {!canWrite && <div className="mb-4"><ReadOnlyNotice /></div>}
      <div className="space-y-4">
        {canWrite && (
          <Card>
            <div className="grid gap-3 md:grid-cols-[14rem_1fr]">
              <div className="space-y-3">
                <WarehouseSelect value={warehouse} onChange={(v) => { setWarehouse(v); lsSet('wms.scan.warehouse', v); focusInput() }} label="Kho đang quét" emptyLabel="— Chưa chọn kho —" />
                {!warehouse && <p className="text-xs text-amber-700">Chưa chọn kho: vận đơn sẽ không ghi nhận kho.</p>}
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={orderMode} onChange={(e) => { setOrderMode(e.target.checked); lsSet('wms.scan.ordermode', e.target.checked ? '1' : '0') }} />Quét kèm mã đơn hàng</label>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={createMissing} onChange={(e) => { setCreateMissing(e.target.checked); lsSet('wms.scan.create', e.target.checked ? '1' : '0') }} />Tạo mới nếu chưa có vận đơn</label>
                <button type="button" className="flex items-center gap-2 text-sm text-ink-700" onClick={() => { const v = !sound; setSound(v); lsSet('wms.scan.sound', v ? '1' : '0') }} aria-pressed={sound}>
                  {sound ? <Volume2 className="h-4 w-4" /> : <VolumeX className="h-4 w-4" />}{sound ? 'Âm báo: bật' : 'Âm báo: tắt'}
                </button>
              </div>
              <div className="space-y-3">
                {orderMode && (
                  <label className="field block">
                    <span>1. Quét mã đơn hàng (Enter để chuyển sang mã vận đơn)</span>
                    <input ref={orderRef} value={order} onChange={(e) => setOrder(e.target.value)} onKeyDown={onOrderKey} autoComplete="off" spellCheck={false}
                      className="!py-3 !text-lg" placeholder="Mã đơn hàng / số đơn…" />
                  </label>
                )}
                <label className="field block">
                  <span>{orderMode ? '2. Quét mã vận đơn' : 'Quét mã vận đơn'} (Enter để ghi nhận)</span>
                  <div className="relative">
                    <ScanLine className="pointer-events-none absolute left-3 top-4 h-5 w-5 text-ink-300" aria-hidden />
                    <input ref={codeRef} value={code} onChange={(e) => setCode(e.target.value)} onKeyDown={onCodeKey} autoComplete="off" autoCapitalize="characters" spellCheck={false}
                      className="!py-3 !pl-10 !font-mono !text-xl" placeholder="Đưa súng quét vào ô này…" autoFocus={!orderMode} />
                  </div>
                </label>
                {pending > 0 && <p className="text-xs text-ink-500" aria-live="polite">Đang xử lý, còn {pending} mã trong hàng đợi…</p>}
              </div>
            </div>
          </Card>
        )}

        <div role="status" aria-live={resp && (resp.result === 'rejected' || resp.result === 'not_found') ? 'assertive' : 'polite'} onClick={focusInput}
          className={`rounded-2xl p-6 text-center shadow-sm transition ${banner?.kind === 'error' ? 'bg-rose-600 text-white' : tone ? tone.box : 'border border-dashed border-ink-300 bg-white text-ink-500'}`}>
          {!banner && <div className="py-6 text-xl font-semibold">Sẵn sàng quét</div>}
          {banner?.kind === 'error' && (
            <>
              <div className="text-3xl font-black tracking-wide">LỖI · CHƯA GHI NHẬN</div>
              <div className="mt-2 break-all font-mono text-2xl">{banner.code}</div>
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
                  {sh.carrier_name || 'Chưa rõ ĐVVC'} · {orderLabel(sh) ? `Đơn ${orderLabel(sh)}` : 'Chưa gắn đơn hàng'}{sh.warehouse_name ? ` · ${sh.warehouse_name}` : ''}
                </div>
              )}
              {resp.warning && <div className="mt-2 rounded-lg bg-white/80 px-3 py-1 text-sm font-medium text-ink-900">{resp.warning}</div>}
              {resp.first_scan && resp.result === 'duplicate' && (
                <div className="mt-1 text-base">Lần đầu: {fmtDateTime(resp.first_scan.scanned_at)}{resp.first_scan.by ? ` · ${resp.first_scan.by}` : ''}{resp.first_scan.shift ? ` · ${resp.first_scan.shift}` : ''}</div>
              )}
            </>
          )}
        </div>

        <section aria-label="Bộ đếm hôm nay" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Đã quét hôm nay" value={fmtNum(c?.today.accepted ?? 0)} sub={c ? `${fmtNum(c.today.ok_new)} vận đơn tạo mới khi quét` : undefined} tone="good" />
          <Stat label="Quét trùng hôm nay" value={fmtNum(c?.today.duplicate ?? 0)} tone={c && c.today.duplicate > 0 ? 'bad' : 'neutral'} />
          <Stat label="Bị từ chối / không thấy" value={fmtNum((c?.today.rejected ?? 0) + (c?.today.not_found ?? 0))} tone={c && c.today.rejected + c.today.not_found > 0 ? 'bad' : 'neutral'} />
          <Stat label="Của tôi hôm nay" value={fmtNum(c?.mine.accepted ?? 0)} sub={`${fmtNum(c?.mine.total ?? 0)} lượt quét`} />
        </section>
        <ErrorBox error={ctx.error} />

        <Card title="20 lượt quét gần nhất (cả kho)" padded={false}>
          <div className="p-4">
            {recent.isLoading && <Spinner />}
            <ErrorBox error={recent.error} onRetry={() => recent.refetch()} />
            {recent.data && recent.data.length === 0 && <Empty>Chưa có lượt quét nào. Quét mã vận đơn đầu tiên để bắt đầu.</Empty>}
            {recent.data && recent.data.length > 0 && (
              <Table head={[{ label: 'Giờ' }, { label: 'Mã vận đơn' }, { label: 'Kết quả' }, { label: 'ĐVVC' }, { label: 'Đơn hàng' }, { label: 'Người quét' }]}>
                {recent.data.map((r) => (
                  <tr key={r.id}>
                    <Td className="num whitespace-nowrap">{fmtTime(r.at)}</Td>
                    <Td className="font-mono">{r.code}</Td>
                    <Td><ResultBadge result={r.result} /></Td>
                    <Td>{r.carrier_name || '—'}</Td>
                    <Td>{r.order_number || (r.shipment_id ? <span className="text-amber-700">Chưa gắn đơn</span> : '—')}</Td>
                    <Td>{r.by || '—'}</Td>
                  </tr>
                ))}
              </Table>
            )}
            <p className="mt-3 text-xs text-ink-500">Lượt quét được ghi lại để đối soát và không thể hoàn tác; nếu quét nhầm, hãy hủy vận đơn ở trang Danh sách vận đơn.</p>
          </div>
        </Card>
      </div>
    </>
  )
}
