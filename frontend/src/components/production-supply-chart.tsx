// Chart view of "So sánh nguồn hàng": one bar per SKU (or code · colour), split by where the goods are, against the quantity the
// suggestion wants on hand. The list view of the same rows is the table of exact figures.
import { useRef, useState } from 'react'
import { Card } from './ui'
import { whyNotComputed, type Row } from './production-supply-compare'
import { MissingHint, notComputed } from './production-missing'
import { fmtDec } from './production-model'
import { fmtNum } from '../lib/format'
import { SERIES } from '../lib/chart'

// Fixed order: ERP warehouse, workshop finished goods, goods still to arrive. Checked with the dataviz validator (light surface).
// `short` is written on the bar itself; `ink` is the text colour that reads on that fill.
const PARTS = [
  { key: 'stock', label: 'Tồn kho ERP', short: 'Tồn kho', color: SERIES[1], ink: '#fff' },
  { key: 'finished', label: 'Xưởng: thành phẩm', short: 'Xưởng', color: SERIES[2], ink: '#06231e' },
  { key: 'incoming', label: 'Hàng sắp về (đang may / chờ theo lệnh)', short: 'Sắp về', color: SERIES[3], ink: '#fff' },
] as const
/** A segment narrower than this share of the track is named under the bar instead of on it. */
const ROOMY = 0.16

const parts = (r: Row) => ({ stock: r.stock ?? 0, finished: r.finished, incoming: r.incoming })
// the suggestion is not goods yet: striped, so it reads apart from what exists
const NEED = 'repeating-linear-gradient(135deg, #ea580c 0 4px, #fb8a4a 4px 7px)'
const GRID = 'grid grid-cols-[1.5rem_minmax(0,1fr)_auto] md:grid-cols-[1.5rem_minmax(8rem,12rem)_1fr_5.5rem_5.5rem]'

/** Name and quantity written on a bar segment; only the number, then nothing, as the segment narrows. */
function SegmentText({ name, value, ink, chip }: { name: string; value: number; ink: string; chip?: string }) {
  return (
    <span className="flex h-full items-center overflow-hidden pl-1 whitespace-nowrap text-[11px] font-semibold leading-none" style={{ color: ink }} aria-hidden>
      <span className="hidden rounded-sm px-1 py-0.5 @[1.75rem]:inline" style={{ background: chip }}><span className="hidden @[6.5rem]:inline">{name} </span>{fmtNum(value)}</span>
    </span>
  )
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-ink-100 bg-white px-4 py-3">
      <div className="text-xs text-ink-500">{label}</div>
      <div className="num text-2xl font-bold text-ink-900">{value}</div>
      {note && <div className="text-xs text-ink-500">{note}</div>}
    </div>
  )
}

export function SupplyChart({ rows, effectiveDays, top, onTop, onFix }: { rows: Row[]; effectiveDays: number; top: number; onTop: (n: number) => void; onFix: (ids: number[]) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const [tip, setTip] = useState<{ i: number; x: number; y: number } | null>(null)
  const shown = rows.slice(0, top)
  const want = (r: Row) => Math.ceil(r.engineRate * effectiveDays)
  const scale = Math.max(1, ...shown.map((r) => Math.max(r.stock ?? 0, 0) + r.finished + r.incoming + r.need), ...shown.map(want))
  const skus = rows.flatMap((r) => r.skus)
  const needSkus = skus.filter((s) => s.forecast.need > 0).length
  const critical = skus.filter((s) => s.forecast.flag === 'critical').length
  const noStock = rows.filter((r) => r.stock == null).length
  const place = (e: React.MouseEvent, i: number) => {
    const b = box.current?.getBoundingClientRect()
    if (b) setTip({ i, x: Math.min(e.clientX - b.left + 14, b.width - 300), y: e.clientY - b.top + 14 })
  }
  const t = tip ? shown[tip.i] : null
  const tWhy = t ? whyNotComputed(t.skus) : null
  const idleSkus = skus.filter(notComputed).length

  return (
    <div className="space-y-4 p-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Tile label="SKU cần đặt thêm" value={fmtNum(needSkus)} note={`trên ${fmtNum(skus.length)} SKU đang lọc${idleSkus ? `, ${fmtNum(idleSkus)} SKU chưa tính được` : ''}`} />
        <Tile label="SKU gấp (sắp hết)" value={fmtNum(critical)} />
        <Tile label="Tổng đề xuất đặt" value={fmtNum(rows.reduce((n, r) => n + r.need, 0))} note="cái" />
        <Tile label="Nguồn hàng đang có" value={fmtNum(rows.reduce((n, r) => n + r.supply, 0))} note="kho ERP + xưởng + hàng chờ" />
      </div>

      <Card padded={false}>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ink-100 px-4 py-3">
          <div>
            <div className="font-semibold">Nguồn hàng so với nhu cầu</div>
            <div className="text-xs text-ink-500">Mỗi thanh là hàng đang có; vạch đen là số cần có để đủ bán {effectiveDays} ngày (TB bán/ngày × {effectiveDays}). Thanh chưa tới vạch đen thì cần đặt thêm.</div>
          </div>
          <label className="flex items-center gap-2 text-sm">Hiện
            <select value={top} onChange={(e) => onTop(Number(e.target.value))} className="!w-20">{[10, 15, 20, 30, 50].map((n) => <option key={n}>{n}</option>)}</select>
            dòng đầu
          </label>
        </div>
        <ul className="flex flex-wrap gap-x-5 gap-y-1 px-4 pt-3 text-xs text-ink-700" aria-label="Chú thích">
          {PARTS.map((p) => <li key={p.key} className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm" style={{ background: p.color }} aria-hidden />{p.label}</li>)}
          <li className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm" style={{ background: NEED }} aria-hidden />Đề xuất đặt</li>
          <li className="flex items-center gap-1.5"><span className="h-4 w-0.5 bg-ink-900" aria-hidden />Cần có để đủ bán {effectiveDays} ngày</li>
        </ul>

        <div ref={box} className="relative px-4 pb-4 pt-2" onMouseLeave={() => setTip(null)}>
          <div className="mb-1 hidden grid-cols-[1.5rem_minmax(8rem,12rem)_1fr_5.5rem_5.5rem] items-end gap-3 text-[11px] font-medium text-ink-500 md:grid">
            <span /><span>Mã · màu</span><span>Hàng đang có (cái)</span><span className="text-right">Đủ bán</span><span className="text-right">Đề xuất đặt</span>
          </div>
          <ol className="space-y-1.5">
            {shown.map((r, i) => {
              const p = parts(r)
              const need = want(r)
              const idle = r.skus.every(notComputed)
              const small = [...PARTS.map((s) => ({ name: s.short, value: p[s.key], color: s.color })), { name: 'Đề xuất', value: r.need, color: SERIES[0] }]
                .filter((x) => x.value > 0 && x.value / scale < ROOMY)
              return (
                <li key={r.key} tabIndex={0} className={`${GRID} items-center gap-x-3 gap-y-1 rounded-lg px-1 py-1.5 outline-none hover:bg-subtle focus-visible:bg-subtle focus-visible:ring-2 focus-visible:ring-brand-500`}
                  onMouseMove={(e) => place(e, i)} onFocus={(e) => { const b = e.currentTarget.getBoundingClientRect(), c = box.current?.getBoundingClientRect(); if (c) setTip({ i, x: Math.min(b.left - c.left + 200, c.width - 300), y: b.bottom - c.top + 4 }) }} onBlur={() => setTip(null)}>
                  <span className={`num text-right text-sm ${i < 10 && r.qty > 0 ? 'font-bold text-brand-700' : 'text-ink-500'}`}>{i + 1}</span>
                  <span className="min-w-0 text-sm"><b>{r.code}</b> · <span className="break-words">{r.color}</span><span className="block text-xs text-ink-500">size {r.size} · bán {fmtNum(r.qty)} / 7 ngày{r.cover != null && <span className="md:hidden"> · đủ {fmtDec(r.cover, 1)} ngày</span>}</span></span>
                  <span className="col-span-2 col-start-2 row-start-2 block min-w-0 md:col-span-1 md:col-start-auto md:row-start-auto">
                  <span className="relative block h-6">
                    <span className="flex h-full gap-0.5" role="img" aria-label={`${r.code} ${r.color}: kho ERP ${fmtNum(p.stock)}, xưởng thành phẩm ${fmtNum(p.finished)}, hàng sắp về ${fmtNum(p.incoming)}, cần ${fmtNum(need)}`}>
                      {PARTS.map((s) => p[s.key] > 0 && <span key={s.key} className="@container h-full first:rounded-l-sm last:rounded-r-[4px]" style={{ width: `${(p[s.key] / scale) * 100}%`, background: s.color, minWidth: 2 }}>{p[s.key] / scale >= ROOMY && <SegmentText name={s.short} value={p[s.key]} ink={s.ink} />}</span>)}
                      {r.need > 0 && <span className="@container h-full rounded-r-[4px]" style={{ width: `${(r.need / scale) * 100}%`, background: NEED, minWidth: 2 }}>{r.need / scale >= ROOMY && <SegmentText name="Đề xuất" value={r.need} ink="#fff" chip="#9a3412" />}</span>}
                    </span>
                    {need > 0 && <span className="absolute -top-1 bottom-[-4px] w-0.5 rounded bg-ink-900" style={{ left: `calc(${Math.min(100, (need / scale) * 100)}% - 1px)` }} aria-hidden />}
                  </span>
                  {small.length > 0 && (
                    <span className="mt-1 flex flex-wrap gap-x-3 text-[11px] leading-tight text-ink-700">
                      {small.map((x) => <span key={x.name} className="flex items-center gap-1"><span className="h-2 w-2 rounded-sm" style={{ background: x.color }} aria-hidden />{x.name} <b className="num">{fmtNum(x.value)}</b></span>)}
                    </span>
                  )}
                  </span>
                  <span className={`num hidden text-right text-sm md:block ${r.cover != null && r.cover < 5 ? 'font-bold text-rose-700' : 'text-ink-700'}`}>{r.cover == null ? '—' : `${fmtDec(r.cover, 1)} ngày`}</span>
                  <span className={`num col-start-3 row-start-1 text-right text-sm md:col-start-auto md:row-start-auto ${r.need > 0 ? 'font-bold text-brand-700' : idle ? 'text-xs text-warning' : 'text-ink-500'}`}>{idle ? <span onMouseMove={(e) => { e.stopPropagation(); setTip(null) }} onFocus={(e) => { e.stopPropagation(); setTip(null) }}><MissingHint skus={r.skus} onFix={onFix}><span className="text-warning underline decoration-dotted underline-offset-2">Chưa tính</span></MissingHint></span> : fmtNum(r.need)}</span>
                </li>
              )
            })}
          </ol>
          {rows.length > shown.length && <p className="mt-3 text-xs text-ink-500">Đang hiện {shown.length} / {fmtNum(rows.length)} dòng theo cách sắp xếp ở trên. Chuyển sang "Danh sách" để xem hết.</p>}
          {noStock > 0 && <p className="mt-1 text-xs text-amber-800">{noStock} dòng chưa nhập tồn kho ERP: thanh chưa gồm hàng trong kho công ty.</p>}

          {t && tip && (
            <div role="tooltip" className="pointer-events-none absolute z-10 w-72 rounded-lg border border-ink-100 bg-white p-3 text-xs shadow-lg" style={{ left: tip.x, top: tip.y }}>
              <div className="mb-1 text-sm font-semibold">{t.code} · {t.color} <span className="font-normal text-ink-500">size {t.size}</span></div>
              <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-0.5">
                <dt className="text-ink-500">Bán 7 ngày</dt><dd className="num text-right">{fmtNum(t.orders)} đơn · {fmtNum(t.qty)} cái</dd>
                <dt className="text-ink-500">TB bán / ngày (7 ngày)</dt><dd className="num text-right">{fmtDec(t.perDay, 1)}</dd>
                <dt className="text-ink-500">TB dùng để tính đề xuất</dt><dd className="num text-right">{fmtDec(t.engineRate, 1)}</dd>
                <dt className="text-ink-500">Tồn kho ERP</dt><dd className="num text-right">{t.stock == null ? 'chưa nhập' : fmtNum(t.stock)}</dd>
                <dt className="text-ink-500">Xưởng: thành phẩm</dt><dd className="num text-right">{fmtNum(t.finished)}</dd>
                <dt className="text-ink-500">Xưởng: đang may</dt><dd className="num text-right">{fmtNum(t.semi)}</dd>
                <dt className="text-ink-500">Hàng chờ theo lệnh</dt><dd className="num text-right">{fmtNum(t.pending)}</dd>
                <dt className="text-ink-500">Hàng sắp về (lấy số lớn hơn)</dt><dd className="num text-right">{fmtNum(t.incoming)}</dd>
                <dt className="text-ink-500">Cần có để đủ {effectiveDays} ngày</dt><dd className="num text-right">{fmtNum(want(t))}</dd>
                <dt className="font-semibold">Đề xuất đặt</dt><dd className="num text-right font-bold text-brand-700">{t.skus.every(notComputed) ? 'Chưa tính' : fmtNum(t.need)}</dd>
              </dl>
              {tWhy && tWhy.count > 0 && <p className="mt-2 border-t border-ink-100 pt-2 text-warning">Vì sao chưa tính: {tWhy.reasons.join('; ')}.</p>}
            </div>
          )}
        </div>
      </Card>
    </div>
  )
}
