// "So sánh nguồn hàng": for every SKU, what sells (orders and units over 7 days) next to what is in the ERP warehouse, in the workshop
// (finished goods, and semi-finished goods at the sewing houses, from the sheet the workshop updates at 22:00) and already ordered.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BarChart3, ChevronRight, ClipboardPlus, Download, Link2, List, RefreshCw, Shuffle, X } from 'lucide-react'
import { Fragment, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Segmented, Select, Table, Td, toastResult, toOptions } from './ui'
import type { ForecastItem, ForecastTable, QuickLine, WorkshopSummary } from './production-model'
import { fmtDec, matches } from './production-model'
import { FlagBadge, ProductThumb, usePermissions } from './production-parts'
import { SupplyChart } from './production-supply-chart'
import { MissingDataModal, MissingHint, notComputed } from './production-missing'
import { get, post, put } from '../lib/api'
import { fmtDate, fmtNum } from '../lib/format'
import { useKept } from '../lib/kept'

type SortKey = 'qty' | 'orders' | 'need' | 'cover' | 'stock' | 'workshop'
const SORTS: [SortKey, string][] = [['qty', 'Bán chạy nhất (SL bán 7 ngày)'], ['orders', 'Nhiều đơn bán nhất (7 ngày)'], ['need', 'Cần đặt nhiều nhất'], ['cover', 'Sắp hết hàng nhất (đủ bán ít ngày)'], ['stock', 'Tồn kho thấp nhất'], ['workshop', 'Xưởng đang giữ nhiều nhất']]
const FLAGS: [string, string][] = [['need', 'Cần đặt'], ['critical', 'Gấp (sắp hết)'], ['ok', 'Đủ hàng'], ['unknown', 'Thiếu dữ liệu']]

/** One display row: a SKU (size) or, grouped, a code · colour with its sizes added up. */
export interface Row {
  key: string; code: string; color: string; size: string; thumb: ForecastItem; skus: ForecastItem[]
  orders: number; qty: number; perDay: number; stock: number | null; finished: number; semi: number; pending: number; supply: number
  /** goods still to arrive, counted once: the larger of the orders' waiting goods and the semi-finished goods at the sewing houses */
  incoming: number
  cover: number | null; need: number; engineRate: number
}

function makeRow(key: string, skus: ForecastItem[], size: string, days: number): Row {
  const first = skus[0]
  const stockKnown = skus.every((s) => s.stock != null)
  const stock = stockKnown ? skus.reduce((n, s) => n + (s.stock ?? 0), 0) : null
  const finished = skus.reduce((n, s) => n + s.workshop_finished, 0)
  const engineRate = skus.reduce((n, s) => n + (s.forecast.sale || 0), 0) // the rate the suggestion uses (set from the sales analysis)
  const perDay = skus.reduce((n, s) => n + s.sold_qty_7d, 0) / days
  return {
    key, code: first.product_code, color: first.color, size, thumb: first, skus,
    orders: skus.reduce((n, s) => n + s.sold_orders_7d, 0), qty: skus.reduce((n, s) => n + s.sold_qty_7d, 0), perDay,
    stock, finished, semi: skus.reduce((n, s) => n + s.workshop_semi, 0), pending: skus.reduce((n, s) => n + s.valid_pending, 0),
    supply: skus.reduce((n, s) => n + s.supply_total, 0), incoming: skus.reduce((n, s) => n + Math.max(s.valid_pending, s.workshop_semi), 0),
    cover: stock != null && perDay > 0 ? (stock + finished) / perDay : null, engineRate,
    need: skus.reduce((n, s) => n + s.forecast.need, 0),
  }
}

const needClass = (n: number) => (n > 0 ? 'text-[17px] font-bold text-brand-700' : 'text-ink-500')
const SIZES = ['S', 'M', 'L', 'XL']

const hasFlag = (s: ForecastItem, flag: string) => !flag
  || (flag === 'need' ? s.forecast.need > 0 : flag === 'critical' ? s.forecast.flag === 'critical' : flag === 'ok' ? s.forecast.flag === 'ok' : ['unknown', 'invalid'].includes(s.forecast.flag))

function bySort(sort: SortKey) {
  const cmp: Record<SortKey, (a: Row, b: Row) => number> = {
    qty: (a, b) => b.qty - a.qty || b.orders - a.orders, orders: (a, b) => b.orders - a.orders || b.qty - a.qty, need: (a, b) => b.need - a.need || b.qty - a.qty,
    cover: (a, b) => (a.cover ?? Infinity) - (b.cover ?? Infinity) || b.qty - a.qty, stock: (a, b) => (a.stock ?? Infinity) - (b.stock ?? Infinity) || b.qty - a.qty,
    workshop: (a, b) => b.finished + b.semi - (a.finished + a.semi) || b.qty - a.qty,
  }
  return (a: Row, b: Row) => cmp[sort](a, b) || a.code.localeCompare(b.code) || a.color.localeCompare(b.color)
}

/** What a person has to change before these SKUs can be calculated. */
export function whyNotComputed(skus: ForecastItem[]) {
  const idle = skus.filter(notComputed)
  const trial = idle.filter((s) => s.health === 'Mở bán').length
  const noStock = idle.filter((s) => s.stock == null).length
  const other = [...new Set(idle.filter((s) => s.health !== 'Mở bán' && s.stock != null).map((s) => s.forecast.basis))]
  return {
    count: idle.length,
    reasons: [
      trial > 0 && `${fmtNum(trial)} SKU đang ở vòng đời "Mở bán" (hệ thống chỉ tự tính khi là "Tăng trưởng")`,
      noStock > 0 && `${fmtNum(noStock)} SKU chưa nhập tồn kho ERP`,
      ...other,
    ].filter((x): x is string => !!x),
  }
}

/** One label for a code · colour: the most pressing state among its sizes. */
function GroupFlag({ skus, onFix }: { skus: ForecastItem[]; onFix: (ids: number[]) => void }) {
  if (skus.some((s) => s.forecast.flag === 'critical')) return <Badge tone="red">Gấp</Badge>
  if (skus.some((s) => s.forecast.need > 0)) return <Badge tone="brand">Cần đặt</Badge>
  const gap = skus.find(notComputed) // missing data matters more than a size that is deliberately not restocked
  if (gap) return <MissingHint skus={skus} onFix={onFix}><FlagBadge forecast={gap.forecast} /></MissingHint>
  const odd = skus.find((s) => s.forecast.flag !== 'ok')
  return odd ? <FlagBadge forecast={odd.forecast} /> : <Badge tone="green">Đủ hàng</Badge>
}

const coverText = (c: number | null) => c == null ? <span className="text-ink-500">—</span> : c < 5 ? <Badge tone="red" icon={false}>{fmtDec(c, 1)} ngày</Badge> : c < 12 ? <Badge tone="amber" icon={false}>{fmtDec(c, 1)} ngày</Badge> : <>{fmtDec(c, 1)} ngày</>

/** The smallest size cover, shown when the code · colour as a whole looks fine but one size is about to run out. */
function LowestSize({ row, days }: { row: Row; days: number }) {
  if (row.cover == null || row.cover < 5) return null
  const low = row.skus.map((s) => ({ size: s.size, cover: s.stock != null && s.sold_qty_7d > 0 ? (s.stock + s.workshop_finished) / (s.sold_qty_7d / days) : null }))
    .filter((x): x is { size: ForecastItem['size']; cover: number } => x.cover != null && x.cover < 5).sort((a, b) => a.cover - b.cover)[0]
  return low ? <div className="text-xs text-danger">size {low.size} còn {fmtDec(low.cover, 1)} ngày</div> : null
}

export function SupplyCompare({ table, onSetup }: { table: ForecastTable; onSetup: () => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const perms = usePermissions()
  const [query, setQuery] = useKept('SupplyCompare.query', '')
  const [codesOn, setCodesOn] = useKept<string[]>('SupplyCompare.codes', [])
  const [colorsOn, setColorsOn] = useKept<string[]>('SupplyCompare.colors', [])
  const [size, setSize] = useKept('SupplyCompare.size', '')
  const [flag, setFlag] = useKept('SupplyCompare.flag', '')
  const [sort, setSort] = useKept<SortKey>('SupplyCompare.sort', 'qty')
  const [split, setSplit] = useKept('SupplyCompare.split', false) // every size opened
  const [opened, setOpened] = useState<Set<string>>(new Set())
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [onlySold, setOnlySold] = useKept('SupplyCompare.onlySold', false)
  const [onlyWorkshop, setOnlyWorkshop] = useKept('SupplyCompare.onlyWorkshop', false)
  const [view, setView] = useKept<'list' | 'chart'>('SupplyCompare.view', 'list')
  const [top, setTop] = useKept('SupplyCompare.top', 15)
  const [dialog, setDialog] = useState<'connect' | 'map' | null>(null)
  const [fixing, setFixing] = useState<number[] | null>(null)

  const shop = useQuery({ queryKey: ['production', 'workshop'], queryFn: () => get<WorkshopSummary>('/production/workshop-stock') })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['production'] }) }
  const sync = useMutation({
    mutationFn: () => post<{ ok: boolean; error?: string; finished?: number; semi?: number }>('/production/workshop-stock/sync'),
    onSuccess: (r) => { refresh(); toastResult(r.ok ? `Đã đọc file xưởng: thành phẩm ${fmtNum(r.finished ?? 0)}, bán thành phẩm ${fmtNum(r.semi ?? 0)}.` : `Chưa đọc được file xưởng: ${r.error}`) },
  })

  const items = table.items
  const codes = useMemo(() => [...new Set(items.map((s) => s.product_code))].sort(), [items])
  const colors = useMemo(() => [...new Set(items.filter((s) => !codesOn.length || codesOn.includes(s.product_code)).map((s) => s.color))].sort(), [items, codesOn])
  const days = table.sold_window.days || 7
  // every filter but the status chips, so each chip can say how many lines it would show
  const matching = useMemo(() => items.filter((s) => (!query || matches(`${s.product_code} ${s.name} ${s.color} ${s.size}`, query)) && (!codesOn.length || codesOn.includes(s.product_code))
    && (!colorsOn.length || colorsOn.includes(s.color)) && (!size || s.size === size) && (!onlySold || s.sold_qty_7d > 0 || s.sold_orders_7d > 0)
    && (!onlyWorkshop || s.workshop_finished + s.workshop_semi > 0)), [items, query, codesOn, colorsOn, size, onlySold, onlyWorkshop])
  const count = (f: string) => new Set(matching.filter((s) => hasFlag(s, f)).map((s) => `${s.product_code}|${s.color}`)).size
  const groups = useMemo(() => {
    const by = new Map<string, ForecastItem[]>()
    for (const s of matching.filter((x) => hasFlag(x, flag))) { const k = `${s.product_code}|${s.color}`; by.set(k, [...(by.get(k) ?? []), s]) }
    const list = [...by.entries()].map(([k, skus]) => makeRow(k, skus, skus.map((s) => s.size).join(' '), days))
    return list.sort(bySort(sort))
  }, [matching, flag, days, sort])
  // the chart and the CSV follow what is on screen: per size when every size is opened, else per code · colour
  const rows = useMemo(() => split ? groups.flatMap((g) => g.skus.map((s) => makeRow(String(s.id), [s], s.size, days))).sort(bySort(sort)) : groups, [groups, split, days, sort])
  const chips = [...codesOn.map((c) => [`Mã ${c}`, () => setCodesOn(codesOn.filter((x) => x !== c))] as const), ...colorsOn.map((c) => [`Màu ${c}`, () => setColorsOn(colorsOn.filter((x) => x !== c))] as const)]
  const sum = (f: (r: Row) => number) => groups.reduce((n, r) => n + f(r), 0)
  const needing = (list: Row[]) => list.flatMap((r) => r.skus).filter((s) => s.forecast.need > 0)
  const chosen = groups.filter((r) => picked.has(r.key) && r.need > 0)
  const ordering = needing(chosen.length ? chosen : groups)
  const orderable = groups.filter((r) => r.need > 0)
  const idle = whyNotComputed(groups.flatMap((r) => r.skus))
  const toggle = (set: Set<string>, key: string) => { const next = new Set(set); if (next.has(key)) next.delete(key); else next.add(key); return next }

  function quickOrder() {
    const quick: QuickLine[] = ordering.map((s) => ({ variant_id: s.id, sku: s.product_code, color: s.color, size: s.size, qty: s.forecast.need, priority: s.priority, goods_type: s.goods_type }))
    navigate('/production/orders/new', { state: { quick } })
  }
  function exportCsv() {
    const head = ['Hạng', 'Mã', 'Màu', 'Size', 'Số đơn bán 7 ngày', 'SL bán 7 ngày', 'TB/ngày', 'Tồn kho ERP', 'Xưởng: thành phẩm', 'Xưởng: bán thành phẩm', 'Hàng chờ theo lệnh', 'Tổng nguồn hàng', 'Đủ bán (ngày)', 'Đề xuất đặt']
    const lines = rows.map((r, i) => [i + 1, r.code, r.color, r.size, r.orders, r.qty, fmtDec(r.perDay, 1), r.stock ?? '', r.finished, r.semi, r.pending, r.supply, r.cover == null ? '' : fmtDec(r.cover, 1), r.need])
    const csv = [head, ...lines].map((l) => l.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(',')).join('\n')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }))
    a.download = `so-sanh-nguon-hang-${table.today}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const clearAll = () => { setQuery(''); setCodesOn([]); setColorsOn([]); setSize(''); setFlag(''); setOnlySold(false); setOnlyWorkshop(false) }

  const w = shop.data
  const stale = w?.last_ok ? Date.now() - new Date(w.last_ok.at).getTime() > 36 * 3600 * 1000 : false
  const win = table.sold_window

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1 text-sm">
            <div className="font-semibold">Tồn kho xưởng (Google Sheets, xưởng cập nhật lúc 22:00 mỗi tối)</div>
            {!w ? <span className="text-ink-500">Đang tải…</span> : !w.config.connected && !w.last_ok ? (
              <span className="text-ink-500">Chưa kết nối file tồn của xưởng. {perms.plan ? 'Bấm "Kết nối file" và dán đường dẫn Google Sheets.' : 'Nhờ người có quyền lập kế hoạch kết nối.'}</span>
            ) : w.last_ok ? (
              <>
                <div>Lần đọc gần nhất <b>{new Date(w.last_ok.at).toLocaleString('vi-VN')}</b> ({w.last_ok.trigger === 'auto' ? 'tự động' : w.last_ok.by || 'thủ công'}) · Thành phẩm sẵn kho <b>{fmtNum(w.last_ok.finished_total)}</b> · Bán thành phẩm đang may <b>{fmtNum(w.last_ok.semi_total)}</b></div>
                <div className="text-ink-500">Đã ghép vào SKU: {fmtNum(w.matched.finished)} thành phẩm, {fmtNum(w.matched.semi)} bán thành phẩm{w.unmatched.length ? <> · <b className="text-amber-800">{w.unmatched.length} dòng chưa ghép được</b></> : ''}</div>
              </>
            ) : <span className="text-ink-500">Đã kết nối nhưng chưa đọc lần nào. Bấm "Cập nhật ngay".</span>}
            {stale && <div className="text-amber-800">Số liệu xưởng đã cũ hơn 1 ngày rưỡi: kiểm tra xem file có được cập nhật lúc 22:00 không.</div>}
            {w?.last_attempt?.status === 'failed' && <div role="alert" className="text-rose-700">Lần đọc {new Date(w.last_attempt.at).toLocaleString('vi-VN')} thất bại: {w.last_attempt.error}</div>}
          </div>
          {perms.plan && (
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={() => setDialog('connect')}><Link2 className="h-4 w-4" />{w?.config.connected ? 'Đổi file' : 'Kết nối file'}</Button>
              {!!w?.unmatched.length && <Button variant="secondary" onClick={() => setDialog('map')}><Shuffle className="h-4 w-4" />Ghép màu ({w.unmatched.length})</Button>}
              <Button loading={sync.isPending} disabled={!w?.config.connected} onClick={() => sync.mutate()}><RefreshCw className="h-4 w-4" />Cập nhật ngay</Button>
            </div>
          )}
        </div>
        {!!w?.last_ok?.issues.length && (
          <details className="mt-3 text-sm"><summary className="cursor-pointer font-medium text-amber-800">{w.last_ok.issues.length} chỗ trong file xưởng cần kiểm tra</summary>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-ink-700">{w.last_ok.issues.slice(0, 30).map((i, n) => <li key={n}>{i.text}</li>)}</ul></details>
        )}
        <ErrorBox error={sync.error ?? shop.error} />
      </Card>

      {win.end && items.filter((s) => s.sold_qty_7d > 0 && !s.forecast.sale).length > 0 && (
        <Notice tone="warning">{items.filter((s) => s.sold_qty_7d > 0 && !s.forecast.sale).length} SKU có bán nhưng chưa có tốc độ bán trong đề xuất nên "Đề xuất đặt" đang bằng 0. Vào <Link className="font-semibold underline" to="/production/analysis">Dữ liệu bán hàng</Link> bấm "Chuyển số bán sang dự báo" (hoặc nhập tay "Bán ngày 1 / 2" ở tab Thiết lập từng SKU).</Notice>
      )}
      {!win.end && <Notice tone="warning">Chưa có file bán hàng nên cột bán chạy đang là 0. Nhập file xuất đơn TikTok Shop ở trang Phân tích bán hàng.</Notice>}

      {idle.count > 0 && (
        <Notice tone="warning">
          <b>{fmtNum(idle.count)} SKU chưa được tính đề xuất</b> nên đang hiện 0{!ordering.length && ' và chưa bấm được "Lên lệnh nhanh"'}. Lý do: {idle.reasons.join('; ')}. <button type="button" onClick={onSetup} className="font-semibold underline">Sửa ở "Thiết lập từng SKU"</button>
        </Notice>
      )}

      <div role="group" aria-label="Lọc theo tình trạng" className="scroll-thin flex gap-2 overflow-x-auto">
        {[['', 'Tất cả'], ...FLAGS].map(([k, t]) => (
          <button key={k} type="button" aria-pressed={flag === k} onClick={() => setFlag(k)}
            className={`flex min-h-10 shrink-0 items-center gap-2 rounded-full border pl-4 pr-1.5 text-sm transition ${flag === k ? 'border-brand-600 bg-brand-50 font-semibold text-brand-800' : 'border-ink-200 bg-white font-medium hover:bg-subtle'}`}>
            {t}<b className={`grid h-7 min-w-7 place-items-center rounded-full px-2 text-[12.5px] ${flag === k ? 'bg-brand-600 text-white' : 'bg-muted'}`}>{count(k)}</b>
          </button>
        ))}
      </div>

      <Card padded={false}>
        <div className="space-y-2.5 border-b border-ink-100 p-3 sm:p-4">
          <div className="flex flex-wrap items-center gap-2">
            <input type="search" className="!w-full sm:!w-60" aria-label="Tìm mã, tên, màu, size" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Tìm mã, tên, màu" />
            <Select prefix="Sắp xếp" value={sort} onChange={(v) => setSort(v as SortKey)} options={SORTS.map(([value, label]) => ({ value, label }))} />
            <Select multiple search prefix="Mã" value={codesOn} onChange={(v) => { setCodesOn(v); setColorsOn([]) }} options={codes.map((c) => ({ value: c, label: c, hint: items.find((s) => s.product_code === c)?.name }))} />
            <Select multiple search prefix="Màu" value={colorsOn} onChange={setColorsOn} options={toOptions(colors)} />
            <Select prefix="Size" value={size} onChange={setSize} options={toOptions(SIZES, 'Tất cả')} />
            <span className="ml-auto" />
            <Segmented label="Cách xem" value={view} onChange={setView} options={[['list', <><List className="h-4 w-4" aria-hidden />Bảng</>], ['chart', <><BarChart3 className="h-4 w-4" aria-hidden />Biểu đồ</>]]} />
          </div>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
            <label className="flex min-h-9 items-center gap-2"><input type="checkbox" checked={onlySold} onChange={(e) => setOnlySold(e.target.checked)} />Chỉ SKU có bán</label>
            <label className="flex min-h-9 items-center gap-2"><input type="checkbox" checked={onlyWorkshop} onChange={(e) => setOnlyWorkshop(e.target.checked)} />Chỉ SKU xưởng đang giữ hàng</label>
            <label className="flex min-h-9 items-center gap-2"><input type="checkbox" checked={split} onChange={(e) => { setSplit(e.target.checked); setOpened(new Set()) }} />Mở hết size</label>
            <span className="ml-auto flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" disabled={!rows.length} onClick={exportCsv}><Download className="h-4 w-4" />Xuất CSV</Button>
              {perms.order && !chosen.length && <Button size="sm" disabled={!ordering.length} onClick={quickOrder}><ClipboardPlus className="h-4 w-4" />Lên lệnh nhanh ({ordering.length})</Button>}
            </span>
          </div>
          {chips.length > 0 && (
            <div className="flex flex-wrap items-center gap-2" aria-label="Bộ lọc đang bật">
              {chips.map(([text, clear]) => <span key={text} className="chip">{text}<button type="button" aria-label={`Bỏ lọc ${text}`} onClick={clear} className="grid h-6 w-6 place-items-center rounded-full hover:bg-brand-100"><X className="h-3 w-3" /></button></span>)}
            </div>
          )}
        </div>
        {groups.length === 0 ? <div className="p-4 text-center"><Empty>Không có SKU phù hợp bộ lọc.</Empty><Button size="sm" variant="ghost" onClick={clearAll}>Xóa bộ lọc</Button></div> : view === 'chart' ? (
          <SupplyChart rows={rows} effectiveDays={table.policy.target_days + table.policy.safe_days + (table.policy.include_lead ? table.policy.lead_days : 0)} top={top} onTop={setTop} onFix={setFixing} />
        ) : (
          <Table stack paginate pageParam="cmp" unit="mã màu" resetKey={`${query}|${codesOn}|${colorsOn}|${size}|${flag}|${sort}|${onlySold}|${onlyWorkshop}`}
            head={[{ label: <input type="checkbox" aria-label="Chọn tất cả mã cần đặt" checked={orderable.length > 0 && orderable.every((r) => picked.has(r.key))} disabled={!orderable.length || !perms.order} onChange={(e) => setPicked(new Set(e.target.checked ? orderable.map((r) => r.key) : []))} />, className: 'w-16' },
              { label: 'Sản phẩm' }, { label: 'Bán 7 ngày', right: true }, { label: 'Tồn kho', right: true }, { label: 'Ở xưởng', right: true }, { label: 'Tổng nguồn', right: true },
              { label: 'Đủ bán', right: true }, { label: 'Đề xuất theo size' }, { label: 'Tổng đặt', right: true }]}
            className="[&_td]:px-2 [&_th]:px-2">
            {groups.map((r, i) => {
              const open = split || opened.has(r.key)
              return (
                <Fragment key={r.key}>
                  <tr className={picked.has(r.key) ? 'is-picked' : ''}>
                    <Td className="cell-corner">
                      <span className="flex items-center gap-1.5">
                        {perms.order && <input type="checkbox" aria-label={`Chọn ${r.code} ${r.color}`} disabled={!r.need} checked={picked.has(r.key) && r.need > 0} onChange={() => setPicked(toggle(picked, r.key))} />}
                        <button type="button" aria-expanded={open} aria-label={`Xem theo size ${r.code} ${r.color}`} disabled={split} onClick={() => setOpened(toggle(opened, r.key))}
                          className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-ink-500 hover:bg-muted max-md:h-10 max-md:w-10"><ChevronRight className={`h-4 w-4 transition ${open ? 'rotate-90' : ''}`} /></button>
                      </span>
                    </Td>
                    <Td className="cell-full min-w-44">
                      <div className="flex items-center gap-2.5 max-md:pr-24">
                        <span className={`w-5 shrink-0 text-right text-sm ${i < 10 && r.qty > 0 ? 'font-bold text-brand-700' : 'text-ink-500'}`} title="Hạng theo cách sắp xếp">{i + 1}</span>
                        <ProductThumb url={r.thumb.photo_url} source={r.thumb.photo_source} label={`${r.code} ${r.color}`} />
                        <div className="min-w-0"><b className="block">{r.code} · {r.color}</b><span className="block max-w-36 truncate text-[13px] text-ink-500">{r.thumb.name}</span></div>
                      </div>
                    </Td>
                    <Td right label="Bán 7 ngày"><b className="text-[15px]">{fmtNum(r.qty)}</b><div className="whitespace-nowrap text-xs text-ink-500">{fmtNum(r.orders)} đơn · {fmtDec(r.perDay, 1)}/ngày</div></Td>
                    <Td right label="Tồn kho ERP">{r.stock == null ? <MissingHint skus={r.skus} onFix={setFixing}><span className="text-xs text-warning">chưa nhập</span></MissingHint> : <b className="text-[15px]">{fmtNum(r.stock)}</b>}</Td>
                    <Td right label="Ở xưởng"><b className="text-[15px]">{fmtNum(r.finished + r.semi)}</b><div className="whitespace-nowrap text-xs text-ink-500">{fmtNum(r.finished)} xong · {fmtNum(r.semi)} may</div></Td>
                    <Td right label="Tổng nguồn"><b className="text-[15px]">{fmtNum(r.supply)}</b>
                      <div className="whitespace-nowrap text-xs text-ink-500" title={r.skus.flatMap((s) => s.pending_sources.filter((p) => p.counted).map((p) => `${p.code}: ${p.qty}${p.eta ? ` · ${fmtDate(p.eta)}` : ''}`)).join('\n')}>chờ lệnh {fmtNum(r.pending)}</div></Td>
                    <Td right label="Đủ bán" className="whitespace-nowrap">{coverText(r.cover)}<LowestSize row={r} days={days} /></Td>
                    <Td label="Đề xuất theo size" className="cell-full">
                      <span className="flex gap-0.5">
                        {SIZES.map((z) => {
                          const sku = r.skus.find((s) => s.size === z)
                          const need = sku?.forecast.need ?? 0
                          return <span key={z} className={`min-w-8 rounded-[7px] px-0.5 pb-0.5 pt-px text-center leading-tight ${need > 0 ? 'bg-brand-100 text-brand-800' : 'bg-muted text-ink-500'}`}><small className="block text-[10.5px] font-semibold">{z}</small><b className="text-[13.5px]">{sku ? fmtNum(need) : '–'}</b></span>
                        })}
                      </span>
                    </Td>
                    <Td right label="Tổng đặt"><span className={needClass(r.need)}>{fmtNum(r.need)}</span><div className="mt-0.5 whitespace-nowrap"><GroupFlag skus={r.skus} onFix={setFixing} /></div></Td>
                  </tr>
                  {open && r.skus.map((s) => {
                    const one = makeRow(String(s.id), [s], s.size, days)
                    return (
                      <tr key={s.id} className="bg-subtle text-[13.5px]">
                        <Td className="cell-desktop">{''}</Td>
                        <Td className="cell-full"><b className="md:pl-[4.4rem]">Size {s.size}</b></Td>
                        <Td right label="Bán 7 ngày">{fmtNum(one.qty)}<span className="text-xs text-ink-500"> · {fmtNum(one.orders)} đơn</span></Td>
                        <Td right label="Tồn kho ERP">{one.stock == null ? '—' : fmtNum(one.stock)}</Td>
                        <Td right label="Ở xưởng">{fmtNum(one.finished + one.semi)}</Td>
                        <Td right label="Tổng nguồn">{fmtNum(one.supply)}</Td>
                        <Td right label="Đủ bán">{one.cover == null ? '—' : `${fmtDec(one.cover, 1)} ngày`}</Td>
                        <Td className="cell-desktop">{''}</Td>
                        <Td right label="Đề xuất"><b>{fmtNum(one.need)}</b><div className="mt-0.5 whitespace-nowrap"><MissingHint skus={[s]} onFix={setFixing}><FlagBadge forecast={s.forecast} /></MissingHint></div></Td>
                      </tr>
                    )
                  })}
                </Fragment>
              )
            })}
            <tr className="bg-subtle font-semibold">
              <Td className="cell-desktop">{''}</Td>
              <Td className="cell-full">Tổng {fmtNum(groups.length)} mã màu</Td>
              <Td right label="Bán 7 ngày">{fmtNum(sum((r) => r.qty))}<div className="whitespace-nowrap text-xs font-normal text-ink-500">{fmtNum(sum((r) => r.orders))} đơn · {fmtDec(sum((r) => r.perDay), 1)}/ngày</div></Td>
              <Td right label="Tồn kho ERP">{fmtNum(sum((r) => r.stock ?? 0))}</Td>
              <Td right label="Ở xưởng">{fmtNum(sum((r) => r.finished + r.semi))}</Td>
              <Td right label="Tổng nguồn">{fmtNum(sum((r) => r.supply))}<div className="whitespace-nowrap text-xs font-normal text-ink-500">chờ lệnh {fmtNum(sum((r) => r.pending))}</div></Td>
              <Td className="cell-desktop">{''}</Td><Td className="cell-desktop">{''}</Td>
              <Td right label="Tổng đặt">{fmtNum(sum((r) => r.need))}</Td>
            </tr>
          </Table>
        )}
      </Card>
      {perms.order && chosen.length > 0 && (
        <div className="sticky bottom-0 z-20 flex flex-wrap items-center gap-3 rounded-xl bg-ink-900 py-2.5 pl-4 pr-3 text-sm text-white shadow-[var(--shadow-pop)]">
          <span className="mr-auto">Đã chọn <b>{fmtNum(chosen.length)}</b> mã màu, đề xuất <b>{fmtNum(chosen.reduce((n, r) => n + r.need, 0))}</b> sản phẩm</span>
          <button type="button" onClick={() => setPicked(new Set())} className="min-h-9 rounded-lg border border-white/30 px-3 font-semibold hover:bg-white/10">Bỏ chọn</button>
          <Button size="sm" onClick={quickOrder}><ClipboardPlus className="h-4 w-4" />Tạo lệnh</Button>
        </div>
      )}
      <Notice tone="info">
        Số bán: {win.start && win.end ? `${fmtDate(win.start)} – ${fmtDate(win.end)} (${win.days} ngày trọn vẹn của số bán TikTok Shop)` : '—'}; "đơn" là số dòng đơn của SKU, "SL" là số cái.
        Cách tính đề xuất: cần = TB bán/ngày × số ngày phủ − (tồn kho ERP + thành phẩm trong xưởng) − hàng chờ, trong đó hàng chờ lấy số <b>lớn hơn</b> giữa hàng chờ theo lệnh và bán thành phẩm đang may, vì hàng đang may thường chính là lệnh đã đặt (không cộng hai lần). SKU chưa nhập tồn kho ERP vẫn báo "thiếu dữ liệu".
      </Notice>

      {fixing && <MissingDataModal ids={fixing} items={items} onClose={() => setFixing(null)} />}
      {dialog === 'connect' && <ConnectModal current={w} onClose={() => setDialog(null)} onDone={(m) => { setDialog(null); refresh(); toastResult(m) }} />}
      {dialog === 'map' && w && <MapModal summary={w} onClose={() => setDialog(null)} />}
    </div>
  )
}

function ConnectModal({ current, onClose, onDone }: { current?: WorkshopSummary; onClose: () => void; onDone: (m: string) => void }) {
  const initial = current?.config.connected ? `https://docs.google.com/spreadsheets/d/${current.config.sheet_id}/edit?gid=${current.config.gid}` : ''
  const [link, setLink] = useState(initial)
  const [auto, setAuto] = useState(current?.config.auto ?? true)
  const save = useMutation({
    mutationFn: async () => { await put('/production/workshop-stock/config', { link, auto }); return post<{ ok: boolean; error?: string }>('/production/workshop-stock/sync') },
    onSuccess: (r) => onDone(r.ok ? 'Đã kết nối và đọc file xưởng.' : `Đã lưu đường dẫn nhưng chưa đọc được: ${r.error}`),
  })
  return (
    <Modal open title="Kết nối file tồn kho của xưởng" onClose={onClose} footer={<><Button variant="secondary" onClick={onClose}>Đóng</Button><Button loading={save.isPending} disabled={link.trim().length < 10} onClick={() => save.mutate()}>Lưu và đọc ngay</Button></>}>
      <div className="space-y-3 text-sm">
        <Field label="Đường dẫn Google Sheets (đúng tab tồn kho)"><input value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://docs.google.com/spreadsheets/d/…/edit?gid=…" /></Field>
        <label className="flex items-center gap-2"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />Tự đọc lại mỗi tối lúc 22:10 (sau khi xưởng cập nhật lúc 22:00)</label>
        <Notice tone="info">File cần chia sẻ "Bất kỳ ai có đường liên kết đều xem được". Hệ thống chỉ đọc, không sửa file và không cần tài khoản Google.</Notice>
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}

function MapModal({ summary, onClose }: { summary: WorkshopSummary; onClose: () => void }) {
  const qc = useQueryClient()
  const save = useMutation({
    mutationFn: (v: { code: string; sheet: string; to: string }) => put('/production/workshop-stock/map', { product_code: v.code, sheet_color_key: v.sheet, color_key: v.to }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  const rows = summary.unmatched
  return (
    <Modal open title="Ghép dòng của xưởng với SKU" onClose={onClose} footer={<Button onClick={onClose}>Xong</Button>}>
      <div className="space-y-3 text-sm">
        <p className="text-ink-500">Chỉ những dòng chưa khớp tự động. Chọn màu trong danh mục, hệ thống nhớ lựa chọn cho các lần đọc sau. "Bỏ qua" cho dòng không cần tính (ví dụ ghi chú).</p>
        {rows.length === 0 && <Empty>Mọi dòng đã được ghép.</Empty>}
        {rows.map((u) => (
          <div key={`${u.kind}|${u.code}|${u.color_key}`} className="rounded-lg border border-ink-100 p-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span><b>{u.raw_code}</b> · {u.raw_color} <Badge tone="gray" icon={false}>{u.kind === 'finished' ? 'thành phẩm' : 'đang may'}</Badge></span>
              <span className="text-ink-500">{Object.entries(u.sizes).map(([s, q]) => `${s}: ${fmtNum(q)}`).join(' · ')}</span>
            </div>
            <div className="text-xs text-amber-800">{u.reason}</div>
            {u.choices.length > 0 && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <select aria-label={`Ghép ${u.raw_code} ${u.raw_color}`} defaultValue={u.suggestions[0]?.color_key ?? ''} id={`map-${u.kind}-${u.code}-${u.color_key}`} className="!w-64">
                  <option value="">Chọn màu trong danh mục…</option>
                  {u.choices.map((c) => <option key={c.color_key} value={c.color_key}>{c.color}{u.suggestions[0]?.color_key === c.color_key ? ' (gợi ý)' : ''}</option>)}
                </select>
                <Button size="sm" loading={save.isPending} onClick={() => { const el = document.getElementById(`map-${u.kind}-${u.code}-${u.color_key}`) as HTMLSelectElement; if (el.value) save.mutate({ code: u.code, sheet: u.color_key, to: el.value }) }}>Ghép</Button>
                <Button size="sm" variant="ghost" onClick={() => save.mutate({ code: u.code, sheet: u.color_key, to: '' })}>Bỏ qua dòng này</Button>
              </div>
            )}
          </div>
        ))}
        <ErrorBox error={save.error} />
      </div>
    </Modal>
  )
}
