// "So sánh nguồn hàng": for every SKU, what sells (orders and units over 7 days) next to what is in the ERP warehouse, in the workshop
// (finished goods, and semi-finished goods at the sewing houses, from the sheet the workshop updates at 22:00) and already ordered.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BarChart3, ChevronDown, ClipboardPlus, Download, Link2, List, RefreshCw, Shuffle, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, Table, Td, toastResult } from './ui'
import type { ForecastItem, ForecastTable, QuickLine, WorkshopSummary } from './production-model'
import { fmtDec, matches } from './production-model'
import { FlagBadge, ProductThumb, usePermissions } from './production-parts'
import { SupplyChart } from './production-supply-chart'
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

const needClass = (n: number) => (n > 0 ? 'font-bold text-brand-700' : 'text-ink-500')

export function SupplyCompare({ table }: { table: ForecastTable }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const perms = usePermissions()
  const [query, setQuery] = useKept('SupplyCompare.query', '')
  const [code, setCode] = useKept('SupplyCompare.code', '')
  const [color, setColor] = useKept('SupplyCompare.color', '')
  const [size, setSize] = useKept('SupplyCompare.size', '')
  const [flag, setFlag] = useKept('SupplyCompare.flag', '')
  const [sort, setSort] = useKept<SortKey>('SupplyCompare.sort', 'qty')
  const [grouped, setGrouped] = useKept('SupplyCompare.grouped', false)
  const [onlySold, setOnlySold] = useKept('SupplyCompare.onlySold', false)
  const [onlyWorkshop, setOnlyWorkshop] = useKept('SupplyCompare.onlyWorkshop', false)
  const [more, setMore] = useKept('SupplyCompare.more', false)
  const [view, setView] = useKept<'list' | 'chart'>('SupplyCompare.view', 'list')
  const [top, setTop] = useKept('SupplyCompare.top', 15)
  const [dialog, setDialog] = useState<'connect' | 'map' | null>(null)

  const shop = useQuery({ queryKey: ['production', 'workshop'], queryFn: () => get<WorkshopSummary>('/production/workshop-stock') })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['production'] }) }
  const sync = useMutation({
    mutationFn: () => post<{ ok: boolean; error?: string; finished?: number; semi?: number }>('/production/workshop-stock/sync'),
    onSuccess: (r) => { refresh(); toastResult(r.ok ? `Đã đọc file xưởng: thành phẩm ${fmtNum(r.finished ?? 0)}, bán thành phẩm ${fmtNum(r.semi ?? 0)}.` : `Chưa đọc được file xưởng: ${r.error}`) },
  })

  const items = table.items
  const codes = useMemo(() => [...new Set(items.map((s) => s.product_code))].sort(), [items])
  const colors = useMemo(() => [...new Set(items.filter((s) => !code || s.product_code === code).map((s) => s.color))].sort(), [items, code])
  const rows = useMemo(() => {
    const visible = items.filter((s) => (!query || matches(`${s.product_code} ${s.name} ${s.color} ${s.size}`, query)) && (!code || s.product_code === code) && (!color || s.color === color)
      && (!size || s.size === size) && (!onlySold || s.sold_qty_7d > 0 || s.sold_orders_7d > 0) && (!onlyWorkshop || s.workshop_finished + s.workshop_semi > 0)
      && (!flag || (flag === 'need' ? s.forecast.need > 0 : flag === 'critical' ? s.forecast.flag === 'critical' : flag === 'ok' ? s.forecast.flag === 'ok' : ['unknown', 'invalid'].includes(s.forecast.flag))))
    let list: Row[]
    if (grouped) {
      const by = new Map<string, ForecastItem[]>()
      for (const s of visible) { const k = `${s.product_code}|${s.color}`; by.set(k, [...(by.get(k) ?? []), s]) }
      list = [...by.entries()].map(([k, skus]) => makeRow(k, skus, skus.map((s) => s.size).join(' '), table.sold_window.days || 7))
    } else list = visible.map((s) => makeRow(String(s.id), [s], s.size, table.sold_window.days || 7))
    const cmp: Record<SortKey, (a: Row, b: Row) => number> = {
      qty: (a, b) => b.qty - a.qty || b.orders - a.orders, orders: (a, b) => b.orders - a.orders || b.qty - a.qty, need: (a, b) => b.need - a.need || b.qty - a.qty,
      cover: (a, b) => (a.cover ?? Infinity) - (b.cover ?? Infinity) || b.qty - a.qty, stock: (a, b) => (a.stock ?? Infinity) - (b.stock ?? Infinity) || b.qty - a.qty,
      workshop: (a, b) => b.finished + b.semi - (a.finished + a.semi) || b.qty - a.qty,
    }
    return list.sort((a, b) => cmp[sort](a, b) || a.code.localeCompare(b.code) || a.color.localeCompare(b.color))
  }, [items, table.sold_window.days, query, code, color, size, flag, sort, grouped, onlySold, onlyWorkshop])
  const activeFilters: [string, string, () => void][] = [
    ...(code ? [['code', `Mã ${code}`, () => { setCode(''); setColor('') }] as [string, string, () => void]] : []),
    ...(color ? [['color', `Màu ${color}`, () => setColor('')] as [string, string, () => void]] : []),
    ...(size ? [['size', `Size ${size}`, () => setSize('')] as [string, string, () => void]] : []),
    ...(flag ? [['flag', FLAGS.find(([k]) => k === flag)?.[1] ?? flag, () => setFlag('')] as [string, string, () => void]] : []),
  ]
  const sum = (f: (r: Row) => number) => rows.reduce((n, r) => n + f(r), 0)
  const ordering = rows.flatMap((r) => r.skus).filter((s) => s.forecast.need > 0)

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

      <Card padded={false}>
        <div className="flex flex-wrap items-end gap-3 p-4 pb-3">
          <Field label="Tìm mã, màu, size" className="min-w-[14rem] flex-1"><input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Ví dụ MIU37 ghi tây" /></Field>
          <Field label="Sắp xếp" className="w-full sm:w-72"><select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>{SORTS.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></Field>
          <Button variant="secondary" aria-expanded={more} onClick={() => setMore(!more)}>Bộ lọc{activeFilters.length > 0 && <span className="rounded-full bg-brand-100 px-1.5 text-xs font-bold text-brand-800">{activeFilters.length}</span>}<ChevronDown className={`h-4 w-4 transition ${more ? 'rotate-180' : ''}`} /></Button>
        </div>
        {more && (
          <div className="filter-grid px-4 pb-3">
            <Field label="Mã"><select value={code} onChange={(e) => { setCode(e.target.value); setColor('') }}><option value="">Tất cả</option>{codes.map((c) => <option key={c}>{c}</option>)}</select></Field>
            <Field label="Màu"><select value={color} onChange={(e) => setColor(e.target.value)}><option value="">Tất cả</option>{colors.map((c) => <option key={c}>{c}</option>)}</select></Field>
            <Field label="Size"><select value={size} onChange={(e) => setSize(e.target.value)}><option value="">Tất cả</option>{['S', 'M', 'L', 'XL'].map((c) => <option key={c}>{c}</option>)}</select></Field>
            <Field label="Tình trạng"><select value={flag} onChange={(e) => setFlag(e.target.value)}><option value="">Tất cả</option>{FLAGS.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></Field>
          </div>
        )}
        {!more && activeFilters.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 px-4 pb-3" aria-label="Bộ lọc đang bật">
            {activeFilters.map(([k, text, clear]) => <span key={k} className="chip">{text}<button type="button" aria-label={`Bỏ lọc ${text}`} onClick={clear} className="grid h-5 w-5 place-items-center rounded-full hover:bg-brand-100"><X className="h-3 w-3" /></button></span>)}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-ink-100 px-4 pb-3 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={onlySold} onChange={(e) => setOnlySold(e.target.checked)} />Chỉ SKU có bán</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={onlyWorkshop} onChange={(e) => setOnlyWorkshop(e.target.checked)} />Chỉ SKU xưởng đang giữ hàng</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={grouped} onChange={(e) => setGrouped(e.target.checked)} />Gộp các size theo mã · màu</label>
          <span className="ml-auto flex flex-wrap gap-2">
            <span className="inline-flex overflow-hidden rounded-lg border border-ink-200" role="group" aria-label="Cách xem">
              <button type="button" aria-pressed={view === 'list'} onClick={() => setView('list')} className="flex items-center gap-1.5 px-3 py-1.5 text-sm aria-pressed:bg-brand-50 aria-pressed:font-semibold aria-pressed:text-brand-700"><List className="h-4 w-4" />Danh sách</button>
              <button type="button" aria-pressed={view === 'chart'} onClick={() => setView('chart')} className="flex items-center gap-1.5 border-l border-ink-200 px-3 py-1.5 text-sm aria-pressed:bg-brand-50 aria-pressed:font-semibold aria-pressed:text-brand-700"><BarChart3 className="h-4 w-4" />Biểu đồ</button>
            </span>
            <Button size="sm" variant="secondary" disabled={!rows.length} onClick={exportCsv}><Download className="h-4 w-4" />Xuất CSV</Button>
            {perms.order && <Button size="sm" disabled={!ordering.length} onClick={quickOrder}><ClipboardPlus className="h-4 w-4" />Lên lệnh nhanh ({ordering.length})</Button>}
          </span>
        </div>
        {rows.length === 0 ? <div className="p-4"><Empty>Không có SKU phù hợp bộ lọc.</Empty></div> : view === 'chart' ? (
          <SupplyChart rows={rows} effectiveDays={table.policy.target_days + table.policy.safe_days + (table.policy.include_lead ? table.policy.lead_days : 0)} top={top} onTop={setTop} />
        ) : (
          <Table paginate pageParam="cmp" unit="dòng" resetKey={`${query}|${code}|${color}|${size}|${flag}|${sort}|${grouped}|${onlySold}|${onlyWorkshop}`}
            freezeFirst head={[{ label: grouped ? 'Hạng · mã · màu (size)' : 'Hạng · mã · màu · size' },
              { label: 'Số đơn bán 7 ngày', right: true }, { label: 'SL bán 7 ngày', right: true }, { label: 'TB bán / ngày', right: true },
              { label: 'Tồn kho ERP', right: true }, { label: 'Xưởng: thành phẩm', right: true }, { label: 'Xưởng: đang may', right: true }, { label: 'Hàng chờ theo lệnh', right: true },
              { label: 'Tổng nguồn hàng', right: true }, { label: 'Đủ bán (ngày)', right: true }, { label: 'Đề xuất đặt', right: true }, { label: 'Tình trạng' }]}>
            {rows.map((r, i) => (
              <tr key={r.key}>
                <Td className="min-w-64">
                  <div className="flex items-center gap-3">
                    <span className={`num w-6 shrink-0 text-right text-sm ${i < 10 && r.qty > 0 ? 'font-bold text-brand-700' : 'text-ink-500'}`}>{i + 1}</span>
                    <ProductThumb url={r.thumb.photo_url} source={r.thumb.photo_source} label={`${r.code} ${r.color}`} />
                    <div className="min-w-0"><b>{r.code}</b> · {r.color}<div className="text-xs text-ink-500">size {r.size}</div></div>
                  </div>
                </Td>
                <Td right><b>{fmtNum(r.orders)}</b></Td>
                <Td right><b>{fmtNum(r.qty)}</b></Td>
                <Td right>{fmtDec(r.perDay, 1)}</Td>
                <Td right>{r.stock == null ? <span className="text-xs text-amber-800">chưa nhập</span> : fmtNum(r.stock)}</Td>
                <Td right>{r.finished ? <b>{fmtNum(r.finished)}</b> : <span className="text-ink-500">0</span>}</Td>
                <Td right>{r.semi ? <b>{fmtNum(r.semi)}</b> : <span className="text-ink-500">0</span>}</Td>
                <Td right><span title={r.skus.flatMap((s) => s.pending_sources.filter((p) => p.counted).map((p) => `${p.code}: ${p.qty}${p.eta ? ` · ${fmtDate(p.eta)}` : ''}`)).join('\n')}>{r.pending ? <b>{fmtNum(r.pending)}</b> : <span className="text-ink-500">0</span>}</span></Td>
                <Td right><b>{fmtNum(r.supply)}</b></Td>
                <Td right>{r.cover == null ? '—' : <span className={r.cover < 5 ? 'font-bold text-rose-700' : ''}>{fmtDec(r.cover, 1)}</span>}</Td>
                <Td right><span className={needClass(r.need)}>{fmtNum(r.need)}</span></Td>
                <Td className="min-w-28">{grouped ? (r.need > 0 ? <Badge tone="amber" icon={false}>{r.skus.filter((s) => s.forecast.need > 0).length} size cần đặt</Badge> : <Badge tone="green" icon={false}>Không cần đặt</Badge>) : <FlagBadge forecast={r.skus[0].forecast} />}</Td>
              </tr>
            ))}
            <tr className="bg-subtle font-semibold">
              <Td>Tổng {fmtNum(rows.length)} dòng</Td>
              <Td right>{fmtNum(sum((r) => r.orders))}</Td><Td right>{fmtNum(sum((r) => r.qty))}</Td><Td right>{fmtDec(sum((r) => r.perDay), 1)}</Td>
              <Td right>{fmtNum(sum((r) => r.stock ?? 0))}</Td><Td right>{fmtNum(sum((r) => r.finished))}</Td><Td right>{fmtNum(sum((r) => r.semi))}</Td><Td right>{fmtNum(sum((r) => r.pending))}</Td>
              <Td right>{fmtNum(sum((r) => r.supply))}</Td><Td right>{''}</Td><Td right>{fmtNum(sum((r) => r.need))}</Td><Td>{''}</Td>
            </tr>
          </Table>
        )}
      </Card>
      <Notice tone="info">
        Số bán: {win.start && win.end ? `${fmtDate(win.start)} – ${fmtDate(win.end)} (${win.days} ngày trọn vẹn của file TikTok Shop đã nhập)` : '—'}; "đơn" là số dòng đơn của SKU, "SL" là số cái.
        Cách tính đề xuất: cần = TB bán/ngày × số ngày phủ − (tồn kho ERP + thành phẩm trong xưởng) − hàng chờ, trong đó hàng chờ lấy số <b>lớn hơn</b> giữa hàng chờ theo lệnh và bán thành phẩm đang may, vì hàng đang may thường chính là lệnh đã đặt (không cộng hai lần). SKU chưa nhập tồn kho ERP vẫn báo "thiếu dữ liệu".
      </Notice>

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
