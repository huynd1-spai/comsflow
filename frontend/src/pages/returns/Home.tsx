// "Trung tâm quản lý hàng hoàn": the working overview of every return / failed-delivery file, as in the team's V25 app.
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { ClipboardCheck, RefreshCw, Upload } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FlowHeader } from '../../components/returns-flow'
import { CaseTable, OfficeOnly, useReturnCarriers } from '../../components/returns-parts'
import { Button, Card, ErrorBox, Field, Pagination, Spinner, Stat, buttonClass } from '../../components/ui'
import type { CaseBrief } from '../../components/returns-model'
import { get } from '../../lib/api'
import { fmtNum } from '../../lib/format'

interface CaseList { total: number; items: CaseBrief[] }
interface Operations { totals: Record<string, number>; states: { state: string; label: string; count: number }[]; waiting_receipts: number }
const CHANNELS: [string, string][] = [['', 'Tất cả sàn'], ['tiktok', 'TikTok'], ['shopee', 'Shopee']]
const CATEGORIES: [string, string, Record<string, string>][] = [
  ['all', 'Tất cả', {}], ['return', 'Trả hàng & hoàn tiền', { workflow: 'customer_return' }], ['refund_only', 'Chỉ hoàn tiền', { state: 'refund_only' }],
  ['failed', 'Hủy / Bom', { workflow: 'delivery_failed' }], ['redelivered', 'Phát lại hàng thành công', { state: 'redelivered' }],
]
const PAGE = 50
const today = () => new Date().toISOString().slice(0, 10)
const yearAgo = () => new Date(Date.now() - 390 * 86_400_000).toISOString().slice(0, 10)

export default function ReturnsHome() {
  const navigate = useNavigate()
  const carriers = useReturnCarriers()
  const [channel, setChannel] = useState('')
  const [category, setCategory] = useState('all')
  const [q, setQ] = useState('')
  const [state, setState] = useState('')
  const [carrier, setCarrier] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [page, setPage] = useState(1)
  const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(1) }
  const base = (over: Record<string, string> = {}) => {
    const cat = CATEGORIES.find(([id]) => id === category)?.[2] ?? {}
    return { q: q.trim() || undefined, state: state || undefined, carrier: carrier || undefined, date_from: from || undefined, date_to: to || undefined, channel: channel || undefined, ...cat, ...over }
  }
  const list = useQuery({ queryKey: ['returns', 'home', channel, category, q, state, carrier, from, to, page], queryFn: () => get<CaseList>('/returns/cases', { ...base(), order: 'date', limit: PAGE, offset: (page - 1) * PAGE }), placeholderData: keepPreviousData })
  const ops = useQuery({ queryKey: ['returns', 'home-ops'], queryFn: () => get<Operations>('/returns/reports/operations', { date_from: yearAgo(), date_to: today(), date_type: 'requested' }) })
  // the counts on the tabs follow every other filter, like V25
  const channelCounts = useQuery({ queryKey: ['returns', 'home-ch', category, q, state, carrier, from, to], queryFn: async () => Object.fromEntries(await Promise.all(CHANNELS.map(async ([id]) => [id, (await get<CaseList>('/returns/cases', { ...base({ channel: id || '' }), limit: 1 })).total]))) })
  const categoryCounts = useQuery({ queryKey: ['returns', 'home-cat', channel, q, state, carrier, from, to], queryFn: async () => Object.fromEntries(await Promise.all(CATEGORIES.map(async ([id, , extra]) => [id, (await get<CaseList>('/returns/cases', { ...base({ workflow: '', state: state || '', ...extra }), limit: 1 })).total]))) })
  const t = ops.data?.totals ?? {}
  const filtered = !!(q || state || carrier || from || to || channel || category !== 'all')
  const clear = () => { setQ(''); setState(''); setCarrier(''); setFrom(''); setTo(''); setChannel(''); setCategory('all'); setPage(1) }
  const stateOptions = useMemo(() => ops.data?.states ?? [], [ops.data])
  return (
    <>
      <FlowHeader title="Trung tâm quản lý hàng hoàn" subtitle="Theo dõi đơn TikTok / Shopee, bom hàng và tiến độ nhận về kho trong một màn hình."
        actions={<><Link to="/returns/import" className={buttonClass('primary')}><Upload className="h-4 w-4" aria-hidden />Nhập dữ liệu</Link>
          <Button variant="secondary" aria-label="Làm mới dữ liệu" onClick={() => { void list.refetch(); void ops.refetch() }}><RefreshCw className="h-4 w-4" /></Button></>} />
      <OfficeOnly>
        <div className="space-y-6">
          <Card title="Lọc tổng quan" description="Danh sách và các chỉ số bên dưới cùng áp dụng bộ lọc này." actions={filtered ? <Button size="sm" variant="secondary" onClick={clear}>Xóa bộ lọc</Button> : undefined}>
            <div className="space-y-4">
              <div role="tablist" aria-label="Lọc theo sàn" className="grid gap-3 sm:grid-cols-3">
                {CHANNELS.map(([id, label]) => (
                  <button key={id || 'all'} role="tab" type="button" aria-selected={channel === id} onClick={() => reset(setChannel)(id)}
                    className={clsx('flex items-center justify-between rounded-xl border px-4 py-3 text-left transition', channel === id ? 'border-brand-500 bg-brand-50' : 'border-ink-100 bg-white hover:border-brand-200')}>
                    <span className="text-sm font-medium text-ink-700">{label}</span><span className="num text-xl font-bold text-ink-900">{fmtNum(channelCounts.data?.[id] ?? 0)}</span>
                  </button>
                ))}
              </div>
              <div role="tablist" aria-label="Lọc danh mục" className="scroll-thin flex max-w-full gap-1 overflow-x-auto rounded-lg bg-muted p-1">
                {CATEGORIES.map(([id, label]) => (
                  <button key={id} role="tab" type="button" aria-selected={category === id} onClick={() => reset(setCategory)(id)}
                    className={clsx('flex min-h-9 items-center gap-2 whitespace-nowrap rounded-md px-3 text-[13px] font-medium transition', category === id ? 'bg-white text-brand-700 shadow-sm' : 'text-ink-700 hover:text-ink-900')}>
                    {label}<span className="num rounded bg-ink-100 px-1.5 text-xs">{fmtNum(categoryCounts.data?.[id] ?? 0)}</span>
                  </button>
                ))}
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <Field label="Tìm mã đơn, vận đơn, SKU" className="lg:col-span-2"><input type="search" value={q} placeholder="Mã đơn, vận đơn, SKU…" onChange={(e) => reset(setQ)(e.target.value)} /></Field>
                <Field label="Trạng thái kho"><select value={state} onChange={(e) => reset(setState)(e.target.value)}><option value="">Tất cả trạng thái</option>{stateOptions.map((s) => <option key={s.state} value={s.state}>{s.label} ({fmtNum(s.count)})</option>)}</select></Field>
                <Field label="Đơn vị vận chuyển"><select value={carrier} onChange={(e) => reset(setCarrier)(e.target.value)}><option value="">Tất cả ĐVVC</option>{(carriers.data ?? []).map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}</select></Field>
                <div className="grid grid-cols-2 gap-2"><Field label="Từ ngày"><input type="date" value={from} max={to || undefined} onChange={(e) => reset(setFrom)(e.target.value)} /></Field><Field label="Đến ngày"><input type="date" value={to} min={from || undefined} onChange={(e) => reset(setTo)(e.target.value)} /></Field></div>
              </div>
            </div>
          </Card>

          <section aria-label="Chỉ số chính" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Link to="/returns/reconcile" className="block"><Stat label="Chờ về kho" value={fmtNum(t.needs_check ?? 0)} sub="Kiện cần tiếp nhận" tone={t.needs_check ? 'bad' : 'neutral'} /></Link>
            <Link to="/returns/inspection" className="block"><Stat label="Đã nhận, chưa bóc" value={fmtNum(t.waiting_inspection ?? 0)} sub="Có thể chuyển sang kiểm ngay" /></Link>
            <Link to="/returns/reconcile?tab=differences" className="block"><Stat label="Thiếu / thừa / hỏng" value={fmtNum((t.received_short ?? 0) + (t.goods_problem ?? 0))} sub="Cần đối soát, lưu bằng chứng" tone={t.goods_problem ? 'bad' : 'neutral'} /></Link>
            <button type="button" onClick={() => navigate('/returns/inspection')} className="rounded-xl border border-brand-200 bg-brand-50 p-4 text-left transition hover:border-brand-500">
              <ClipboardCheck className="h-5 w-5 text-brand-600" aria-hidden /><div className="mt-2 text-base font-semibold text-ink-900">Trạm kiểm đếm</div><div className="text-sm text-ink-500">Quét lại để mở hồ sơ →</div>
            </button>
          </section>

          <Card title={`Đơn hoàn & giao thất bại · ${fmtNum(list.data?.total ?? 0)} hồ sơ`} padded={false}>
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {list.isLoading && <Spinner />}
            {list.data && (
              <>
                <CaseTable rows={list.data.items} onOpen={(id) => navigate(`/returns/cases?case=${id}`)} empty="Không có hồ sơ khớp bộ lọc." />
                <Pagination page={page} pageSize={PAGE} total={list.data.total} onPage={setPage} unit="hồ sơ" busy={list.isFetching} />
              </>
            )}
          </Card>
        </div>
      </OfficeOnly>
    </>
  )
}
